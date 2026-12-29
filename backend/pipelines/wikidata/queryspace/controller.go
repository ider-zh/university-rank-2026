//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"syscall"
	"time"
)

type Campaign struct {
	Dump         string `json:"dump"`
	Framer       string `json:"framer"`
	FramerHash   string `json:"framer_sha256"`
	Verification string `json:"verification_report"`
	Snapshot     string `json:"snapshot_id"`
}
type Ack struct {
	Input  Shard  `json:"input"`
	Hash   string `json:"output_manifest_sha256"`
	Counts Counts `json:"counts"`
}
type outcome struct {
	Name   string
	Counts Counts
	Err    error
}

func verifyCommitted(batch string, shard Shard, deep bool) (Result, error) {
	var result Result
	if e := readJSON(filepath.Join(batch, "manifest.json"), &result); e != nil {
		return result, e
	}
	if !result.RawOK || !result.CountsOK || len(result.Shards) != 1 || result.Shards[0].Input != shard || result.Counts["entities"] != shard.Count {
		return result, errors.New("committed shard audit mismatch")
	}
	if len(result.Shards[0].Files) != len(tables) {
		return result, errors.New("incomplete committed tables")
	}
	for _, table := range tables {
		info, ok := result.Shards[0].Files[table]
		if !ok {
			return result, errors.New("missing committed table")
		}
		p, e := safeJoin(batch, info.File)
		if e != nil {
			return result, e
		}
		s, e := os.Stat(p)
		if e != nil {
			return result, e
		}
		if s.Size() != info.Bytes {
			return result, errors.New("committed output size mismatch")
		}
		if deep {
			sha, e := hashFile(p)
			if e != nil {
				return result, e
			}
			if sha != info.SHA {
				return result, errors.New("committed output checksum mismatch")
			}
		}
	}
	return result, nil
}
func processShard(ctx context.Context, root string, shard Shard, config Campaign, c *Config) (Counts, error) {
	name := strings.TrimSuffix(shard.File, ".ndjson.zst")
	if name == shard.File || filepath.Base(name) != name {
		return nil, errors.New("invalid shard name")
	}
	batch := filepath.Join(root, "batches", name)
	ackpath := filepath.Join(root, "ndjson", shard.File+".ack")
	if exists(ackpath) && !exists(filepath.Join(batch, "manifest.json")) {
		return nil, errors.New("acknowledged batch lost manifest")
	}
	var result Result
	var e error
	if exists(filepath.Join(batch, "manifest.json")) {
		result, e = verifyCommitted(batch, shard, true)
		if e != nil {
			return nil, e
		}
	} else {
		if exists(batch) {
			attempts := filepath.Join(root, "failed-attempts")
			if e = os.MkdirAll(attempts, 0750); e != nil {
				return nil, e
			}
			if e = os.Rename(batch, filepath.Join(attempts, fmt.Sprintf("%s-go-%d", name, time.Now().UnixNano()))); e != nil {
				return nil, e
			}
		}
		input := filepath.Join(root, "inputs", name)
		if e = os.MkdirAll(input, 0750); e != nil {
			return nil, e
		}
		link := filepath.Join(input, shard.File)
		if !exists(link) {
			if e = os.Symlink(filepath.Join(root, "ndjson", shard.File), link); e != nil {
				return nil, e
			}
		}
		stat, e := os.Stat(config.Dump)
		if e != nil {
			return nil, e
		}
		if e = atomicJSON(filepath.Join(input, "manifest.json"), map[string]any{"source_size": stat.Size(), "source_mtime_ns": stat.ModTime().UnixNano(), "scan_complete": false, "shards": []Shard{shard}}); e != nil {
			return nil, e
		}
		result, e = build(ctx, input, batch, config.Snapshot, config.Verification, c)
		if e != nil {
			return nil, e
		}
		if _, e = verifyCommitted(batch, shard, true); e != nil {
			return nil, e
		}
	}
	sha, e := hashFile(filepath.Join(batch, "manifest.json"))
	if e != nil {
		return nil, e
	}
	if exists(ackpath) {
		var prior Ack
		if e = readJSON(ackpath, &prior); e != nil {
			return nil, e
		}
		if prior.Input != shard || prior.Hash != sha || !reflect.DeepEqual(prior.Counts, result.Counts) {
			return nil, errors.New("prior ack commitment differs")
		}
	} else {
		if e = atomicJSON(ackpath, map[string]any{"input": shard, "output_manifest_sha256": sha, "counts": result.Counts, "publication_allowed": false}); e != nil {
			return nil, e
		}
	}
	// Retire only the exact generated spool pathname after durable, verified output.
	p, e := safeJoin(filepath.Join(root, "ndjson"), shard.File)
	if e != nil {
		return nil, e
	}
	if e = os.Remove(p); e != nil && !os.IsNotExist(e) {
		return nil, e
	}
	if e = syncDir(filepath.Join(root, "ndjson")); e != nil {
		return nil, e
	}
	return result.Counts, nil
}
func alive(pid int) bool {
	if pid <= 0 {
		return false
	}
	b, e := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	return e == nil && !strings.Contains(string(b), ") Z ")
}
func freeBytes(root string) (uint64, error) {
	var stat syscall.Statfs_t
	e := syscall.Statfs(root, &stat)
	return stat.Bavail * uint64(stat.Bsize), e
}
func run(ctx context.Context, root string, pid int, reserve uint64, c *Config) error {
	root, e := filepath.Abs(root)
	if e != nil {
		return e
	}
	lock, e := os.OpenFile(filepath.Join(root, "controller.lock"), os.O_CREATE|os.O_RDWR, 0640)
	if e != nil {
		return e
	}
	defer lock.Close()
	if e = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); e != nil {
		return errors.New("another controller owns this campaign")
	}
	var config Campaign
	if e = readJSON(filepath.Join(root, "campaign.json"), &config); e != nil {
		return e
	}
	stat, e := os.Stat(config.Dump)
	if e != nil {
		return e
	}
	var verified struct {
		Status string `json:"status"`
		Source struct {
			Filename string `json:"filename"`
			Size     int64  `json:"size_bytes"`
			Mtime    int64  `json:"mtime_ns"`
		} `json:"source"`
	}
	if e = readJSON(config.Verification, &verified); e != nil {
		return e
	}
	if verified.Status != "checksum_verified" || verified.Source.Filename != filepath.Base(config.Dump) || verified.Source.Size != stat.Size() || verified.Source.Mtime != stat.ModTime().UnixNano() {
		return errors.New("verified dump changed")
	}
	if !exists(filepath.Join(root, "ndjson", "manifest.json")) {
		if !alive(pid) {
			return errors.New("a live source framer PID is required; refusing silent BZ2 replay")
		}
		command, e := os.ReadFile(fmt.Sprintf("/proc/%d/cmdline", pid))
		if e != nil {
			return e
		}
		args := strings.Split(string(command), "\x00")
		expectedFramer := config.Framer
		if c.FramerOverride != "" {
			expectedFramer = c.FramerOverride
		}
		if len(args) < 2 || args[0] != expectedFramer {
			return errors.New("adopted process is not the original framer")
		}
		dumpOK, outputOK := false, false
		for i := 1; i+1 < len(args); i++ {
			if args[i] == "--input" && args[i+1] == config.Dump {
				dumpOK = true
			}
			if args[i] == "--output" && args[i+1] == filepath.Join(root, "ndjson") {
				outputOK = true
			}
		}
		if !dumpOK || !outputOK {
			return errors.New("framer input/output differs")
		}
		sha, e := hashFile(config.Framer)
		if e != nil {
			return e
		}
		if sha != config.FramerHash {
			return errors.New("framer binary changed")
		}
	}
	originalHash, e := hashFile(filepath.Join(root, "campaign.json"))
	if e != nil {
		return e
	}
	exe, _ := os.Executable()
	exeHash, e := hashFile(exe)
	if e != nil {
		return e
	}
	duckHash, e := hashFile(c.DuckDB)
	if e != nil {
		return e
	}
	migration := map[string]any{"implementation": protocol, "original_campaign_sha256": originalHash, "binary_sha256": exeHash, "duckdb_sha256": duckHash, "duckdb_version": "2.0.0", "cpu_budget": c.CPU, "sql_workers": c.SQLWorkers, "audit_workers": c.AuditWorkers, "batch_workers": c.BatchWorkers, "merge_threads": c.MergeThreads, "partition_bytes": c.PartitionBytes, "memory_limit_per_sql_process": c.Memory, "adopted_framer_pid": pid, "no_bz2_replay": true, "publication_allowed": false}
	if c.FramerOverride != "" {
		overrideHash, e := hashFile(c.FramerOverride)
		if e != nil {
			return e
		}
		migration["replacement_framer"] = c.FramerOverride
		migration["replacement_framer_sha256"] = overrideHash
		migration["no_bz2_replay"] = false
		migration["recovery"] = "verified_shard_boundary_compressed_prefix_scan_without_prefix_decompression"
	}
	migrationPath := filepath.Join(root, "campaign-go.json")
	if exists(migrationPath) {
		var prior map[string]any
		if e = readJSON(migrationPath, &prior); e != nil {
			return e
		}
		b, e := json.Marshal(migration)
		if e != nil {
			return e
		}
		var current map[string]any
		if e = json.Unmarshal(b, &current); e != nil {
			return e
		}
		delete(prior, "adopted_framer_pid")
		delete(current, "adopted_framer_pid")
		if !reflect.DeepEqual(prior, current) {
			return errors.New("migration binary/engine/resources changed; record a new migration explicitly")
		}
	} else {
		if e = atomicJSON(migrationPath, migration); e != nil {
			return e
		}
	}
	if exists(filepath.Join(root, "manifest.json")) {
		return nil
	}
	workerCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	jobs := make(chan Shard, c.BatchWorkers)
	done := make(chan outcome, c.BatchWorkers)
	var wg sync.WaitGroup
	for i := 0; i < c.BatchWorkers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for shard := range jobs {
				counts, e := processShard(workerCtx, root, shard, config, c)
				done <- outcome{Name: shard.File, Counts: counts, Err: e}
			}
		}()
	}
	seen := map[string]bool{}
	pending := map[string]bool{}
	counts := newCounts()
	completed := 0
	var runErr error
	var inherited struct {
		Completed int    `json:"completed_batches"`
		Counts    Counts `json:"counts"`
	}
	readJSON(filepath.Join(root, "status.json"), &inherited)
	saveStatus := func(state string) error {
		free, e := freeBytes(root)
		if e != nil {
			return e
		}
		var active []string
		for name := range pending {
			active = append(active, name)
		}
		displayCompleted, displayCounts := completed, counts
		if state == "running" && completed < inherited.Completed {
			state = "revalidating_previous_batches"
			displayCompleted = inherited.Completed
			displayCounts = inherited.Counts
		}
		return atomicJSON(filepath.Join(root, "status.json"), map[string]any{"status": state, "implementation": protocol, "completed_batches": displayCompleted, "active_batches": active, "counts": displayCounts, "revalidated_or_new_batches": completed, "inherited_completed_batches": inherited.Completed, "scan_complete": false, "free_bytes": free, "updated_at_unix": float64(time.Now().UnixNano()) / 1e9, "cpu_budget": c.CPU, "sql_workers": c.SQLWorkers, "audit_workers": c.AuditWorkers, "batch_workers": c.BatchWorkers, "publication_allowed": false})
	}
loop:
	for {
		if e = ctx.Err(); e != nil {
			runErr = e
			break
		}
		free, e := freeBytes(root)
		if e != nil || free < reserve {
			runErr = errors.New("free-space reserve reached")
			break
		}
		current, e := os.Stat(config.Dump)
		if e != nil || current.Size() != stat.Size() || current.ModTime() != stat.ModTime() {
			runErr = errors.New("dump changed during migration")
			break
		}
		metas, e := filepath.Glob(filepath.Join(root, "ndjson", "part-*.ndjson.zst.json"))
		if e != nil {
			runErr = e
			break
		}
		for _, meta := range metas {
			if len(pending) >= c.BatchWorkers {
				break
			}
			if seen[meta] {
				continue
			}
			var shard Shard
			if e = readJSON(meta, &shard); e != nil {
				runErr = e
				break loop
			}
			seen[meta] = true
			pending[shard.File] = true
			jobs <- shard
		}
		draining := true
		for draining {
			select {
			case result := <-done:
				delete(pending, result.Name)
				if result.Err != nil {
					runErr = fmt.Errorf("batch %s: %w", result.Name, result.Err)
					break loop
				}
				completed++
				counts.add(result.Counts)
			default:
				draining = false
			}
		}
		if e = saveStatus("running"); e != nil {
			runErr = e
			break
		}
		if exists(filepath.Join(root, "ndjson", "manifest.json")) {
			var source struct {
				Shards []Shard `json:"shards"`
			}
			if e = readJSON(filepath.Join(root, "ndjson", "manifest.json"), &source); e != nil {
				runErr = e
				break
			}
			if completed == len(source.Shards) && len(pending) == 0 {
				break
			}
		} else if !alive(pid) {
			runErr = errors.New("adopted framer exited without complete source manifest")
			break
		}
		select {
		case <-ctx.Done():
			runErr = ctx.Err()
			break loop
		case <-time.After(300 * time.Millisecond):
		}
	}
	if runErr != nil {
		cancel()
	}
	close(jobs)
	// Drain outstanding results so cancelled workers can always terminate cleanly.
	wait := make(chan struct{})
	go func() { wg.Wait(); close(wait) }()
	for {
		select {
		case <-done:
		case <-wait:
			goto drained
		}
	}
drained:
	if runErr != nil {
		saveStatus("failed")
		return runErr
	}
	if e = saveStatus("finalizing"); e != nil {
		return e
	}
	if e = finalize(ctx, root, config, c); e != nil {
		saveStatus("failed")
		return e
	}
	var final map[string]json.RawMessage
	if e = readJSON(filepath.Join(root, "manifest.json"), &final); e != nil {
		return e
	}
	return atomicJSON(filepath.Join(root, "status.json"), map[string]any{"status": "complete", "implementation": protocol, "completed_batches": completed, "counts": counts, "scan_complete": json.RawMessage(final["scan_complete"]), "updated_at_unix": float64(time.Now().UnixNano()) / 1e9, "publication_allowed": false})
}
func finalize(ctx context.Context, root string, config Campaign, c *Config) error {
	var source struct {
		Entities int64   `json:"entities"`
		Complete bool    `json:"scan_complete"`
		Shards   []Shard `json:"shards"`
	}
	if e := readJSON(filepath.Join(root, "ndjson", "manifest.json"), &source); e != nil {
		return e
	}
	totals := newCounts()
	paths := map[string][]string{}
	for _, shard := range source.Shards {
		name := strings.TrimSuffix(shard.File, ".ndjson.zst")
		batch := filepath.Join(root, "batches", name)
		result, e := verifyCommitted(batch, shard, false)
		if e != nil {
			return e
		}
		var ack Ack
		if e = readJSON(filepath.Join(root, "ndjson", shard.File+".ack"), &ack); e != nil {
			return e
		}
		sha, e := hashFile(filepath.Join(batch, "manifest.json"))
		if e != nil {
			return e
		}
		if ack.Input != shard || ack.Hash != sha {
			return errors.New("final acknowledgment mismatch")
		}
		totals.add(result.Counts)
		for _, table := range tables {
			p, e := safeJoin(batch, result.Shards[0].Files[table].File)
			if e != nil {
				return e
			}
			paths[table] = append(paths[table], literal(p))
		}
	}
	if totals["entities"] != source.Entities {
		return errors.New("full source entity count differs")
	}
	// The framer and batch workers have finished; give final SQL the full CPU budget.
	final := *c
	final.slots = make(chan struct{}, c.CPU)
	final.Memory = "256GB"
	dir := filepath.Join(root, "go-final-audit")
	script := settings(&final, dir, c.CPU)
	for _, table := range tables {
		script += "CREATE OR REPLACE VIEW " + table + " AS SELECT " + literal(config.Snapshot) + " AS snapshot_id,* FROM read_parquet([" + strings.Join(paths[table], ",") + "]);\n"
	}
	script += "CREATE OR REPLACE VIEW entity_raw AS SELECT snapshot_id,entity_id,entity_sha256,raw_json FROM entities;\n"
	script += assertion("(SELECT count(*)-count(DISTINCT entity_id) FROM entities)=0", "duplicate source entity IDs")
	for _, table := range tables {
		script += assertion(fmt.Sprintf("(SELECT count(*) FROM %s)=%d", table, totals[table]), "final table count differs: "+table)
	}
	if e := final.sql(ctx, dir, filepath.Join(root, "query.duckdb"), script, c.CPU); e != nil {
		return e
	}
	sourceHash, e := hashFile(filepath.Join(root, "ndjson", "manifest.json"))
	if e != nil {
		return e
	}
	configHash, e := hashFile(filepath.Join(root, "campaign.json"))
	if e != nil {
		return e
	}
	migrationHash, e := hashFile(filepath.Join(root, "campaign-go.json"))
	if e != nil {
		return e
	}
	var verified json.RawMessage
	if e = readJSON(config.Verification, &verified); e != nil {
		return e
	}
	exe, _ := os.Executable()
	finalizerHash, e := hashFile(exe)
	if e != nil {
		return e
	}
	return atomicJSON(filepath.Join(root, "manifest.json"), map[string]any{"backend": "lossless_streaming_parquet_v1", "implementation": protocol, "snapshot_id": config.Snapshot, "scan_complete": source.Complete, "counts": totals, "batch_count": len(source.Shards), "raw_byte_audit_passed": true, "projection_counts_audit_passed": true, "source_verification": verified, "config_sha256": configHash, "go_migration_sha256": migrationHash, "source_manifest_sha256": sourceHash, "finalizer_binary_sha256": finalizerHash, "finalizer_open_file_soft_limit": openFileLimit(), "publication_allowed": false, "global_id_bucketing": false})
}
