//go:build linux

// Local Go orchestration and independent audits; DuckDB remains the SQL/Parquet engine.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"reflect"
	"runtime"
	"sort"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/klauspost/compress/zstd"
)

const protocol = "lossless-go-query-space-v1.1"

var tables = []string{"entities", "terms", "sitelinks", "statements"}

type Counts map[string]int64

func (c Counts) add(other Counts) {
	for k, v := range other {
		c[k] += v
	}
}
func newCounts() Counts {
	return Counts{"entities": 0, "terms": 0, "sitelinks": 0, "statements": 0, "references": 0, "qualifier_properties": 0}
}

type Shard struct {
	File  string `json:"file"`
	Count int64  `json:"count"`
	Bytes int64  `json:"uncompressed_bytes"`
	Hash  string `json:"entity_multiset_sha256"`
}
type FileInfo struct {
	File  string `json:"file"`
	SHA   string `json:"sha256"`
	Bytes int64  `json:"bytes"`
}
type Result struct {
	Counts   Counts `json:"counts"`
	RawOK    bool   `json:"raw_byte_audit_passed"`
	CountsOK bool   `json:"projection_counts_audit_passed"`
	Shards   []struct {
		Input Shard               `json:"input"`
		Files map[string]FileInfo `json:"files"`
	} `json:"shards"`
}
type Config struct {
	DuckDB                                                    string
	FramerOverride                                            string
	ReadOnly                                                  bool
	OpenFiles                                                 uint64
	CPU, SQLWorkers, AuditWorkers, BatchWorkers, MergeThreads int
	PartitionBytes                                            int64
	Memory                                                    string
	slots                                                     chan struct{}
	auditSlots                                                chan struct{}
}

func readJSON(path string, v any) error {
	b, e := os.ReadFile(path)
	if e != nil {
		return e
	}
	return json.Unmarshal(b, v)
}
func hashFile(path string) (string, error) {
	f, e := os.Open(path)
	if e != nil {
		return "", e
	}
	defer f.Close()
	h := sha256.New()
	_, e = io.Copy(h, f)
	return hex.EncodeToString(h.Sum(nil)), e
}
func atomicJSON(path string, v any) error {
	b, e := json.MarshalIndent(v, "", "  ")
	if e != nil {
		return e
	}
	b = append(b, '\n')
	f, e := os.OpenFile(path+".partial", os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0640)
	if e != nil {
		return e
	}
	if _, e = f.Write(b); e == nil {
		e = f.Sync()
	}
	ce := f.Close()
	if e == nil {
		e = ce
	}
	if e != nil {
		return e
	}
	if e = os.Rename(path+".partial", path); e != nil {
		return e
	}
	return syncDir(filepath.Dir(path))
}
func syncDir(path string) error {
	f, e := os.Open(path)
	if e != nil {
		return e
	}
	defer f.Close()
	return f.Sync()
}
func exists(path string) bool { _, e := os.Stat(path); return e == nil }
func safeJoin(root, name string) (string, error) {
	p := filepath.Join(root, name)
	r, e := filepath.Rel(root, p)
	if e != nil || filepath.IsAbs(name) || r == ".." || strings.HasPrefix(r, ".."+string(os.PathSeparator)) {
		return "", errors.New("path escapes private workspace")
	}
	return p, nil
}
func literal(s string) string { return "'" + strings.ReplaceAll(s, "'", "''") + "'" }
func multi(hashes []string) string {
	sort.Strings(hashes)
	h := sha256.New()
	for _, s := range hashes {
		io.WriteString(h, s+"\n")
	}
	return hex.EncodeToString(h.Sum(nil))
}
func acquire(ctx context.Context, slots chan struct{}, n int) error {
	// Serialize weighted admission; partial acquisitions can otherwise deadlock mergers.
	for i := 0; i < n; i++ {
		select {
		case slots <- struct{}{}:
		case <-ctx.Done():
			for j := 0; j < i; j++ {
				<-slots
			}
			return ctx.Err()
		}
	}
	return nil
}

var admission sync.Mutex

func (c *Config) sql(ctx context.Context, dir, db, script string, threads int) error {
	admission.Lock()
	e := acquire(ctx, c.slots, threads)
	admission.Unlock()
	if e != nil {
		return e
	}
	defer func() {
		for i := 0; i < threads; i++ {
			<-c.slots
		}
	}()
	if e = os.MkdirAll(dir, 0750); e != nil {
		return e
	}
	sqlPath := filepath.Join(dir, "query.sql")
	if e = os.WriteFile(sqlPath, []byte(script), 0640); e != nil {
		return e
	}
	log, e := os.OpenFile(filepath.Join(dir, "duckdb.log"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0640)
	if e != nil {
		return e
	}
	defer log.Close()
	args := []string{"-batch", "-bail", "-init", "/dev/null", db, "-f", sqlPath}
	if c.ReadOnly {
		args = append([]string{"-readonly"}, args...)
	}
	cmd := exec.CommandContext(ctx, c.DuckDB, args...)
	cmd.Stdout = log
	cmd.Stderr = log
	cmd.Env = append(os.Environ(), "OMP_NUM_THREADS=1", "OPENBLAS_NUM_THREADS=1")
	if e = cmd.Run(); e != nil {
		return fmt.Errorf("DuckDB failed; private diagnostic: %s: %w", filepath.Join(dir, "duckdb.log"), e)
	}
	return nil
}
func settings(c *Config, dir string, threads int) string {
	return fmt.Sprintf("SET threads=%d; SET memory_limit=%s; SET temp_directory=%s; SET enable_progress_bar=false;\n", threads, literal(c.Memory), literal(filepath.Join(dir, "spill")))
}
func assertion(condition, message string) string {
	return "SELECT CASE WHEN " + condition + " THEN true ELSE error(" + literal(message) + ") END;\n"
}
func countAuditSQL(dir string) string {
	return "COPY (SELECT (SELECT count(*) FROM entities) AS entities,(SELECT count(*) FROM terms) AS terms,(SELECT count(*) FROM sitelinks) AS sitelinks,(SELECT count(*) FROM statements) AS statements,(SELECT coalesce(sum(reference_count),0) FROM statements) AS references,(SELECT coalesce(sum(qualifier_property_count),0) FROM statements) AS qualifier_properties) TO " + literal(filepath.Join(dir, "counts.json")) + " (FORMAT JSON,ARRAY true);\n" +
		"COPY (SELECT sha256(raw_json) AS hash FROM entities ORDER BY hash) TO " + literal(filepath.Join(dir, "hashes.txt")) + " (FORMAT CSV,HEADER false);\n"
}
func readAudit(dir string) (Counts, []string, error) {
	var rows []Counts
	if e := readJSON(filepath.Join(dir, "counts.json"), &rows); e != nil {
		return nil, nil, e
	}
	if len(rows) != 1 {
		return nil, nil, errors.New("missing SQL count audit")
	}
	b, e := os.ReadFile(filepath.Join(dir, "hashes.txt"))
	if e != nil {
		return nil, nil, e
	}
	var hashes []string
	for _, s := range strings.Fields(string(b)) {
		if len(s) != 64 {
			return nil, nil, errors.New("invalid engine hash")
		}
		hashes = append(hashes, s)
	}
	return rows[0], hashes, nil
}

// Independently inspect source JSON, including unknown/deprecated/no-value statements.
// RawMessage avoids decoding numeric values or reconstructing source bytes.
func inspect(line []byte) (Counts, string, error) {
	var item struct {
		ID           string                       `json:"id"`
		Type         string                       `json:"type"`
		Labels       map[string]json.RawMessage   `json:"labels"`
		Descriptions map[string]json.RawMessage   `json:"descriptions"`
		Aliases      map[string][]json.RawMessage `json:"aliases"`
		Sitelinks    map[string]json.RawMessage   `json:"sitelinks"`
		Claims       map[string][]struct {
			References []json.RawMessage          `json:"references"`
			Qualifiers map[string]json.RawMessage `json:"qualifiers"`
		} `json:"claims"`
	}
	if e := json.Unmarshal(line, &item); e != nil {
		return nil, "", e
	}
	if item.ID == "" || item.Type == "" {
		return nil, "", errors.New("missing source identity")
	}
	c := newCounts()
	c["entities"] = 1
	c["terms"] = int64(len(item.Labels) + len(item.Descriptions))
	c["sitelinks"] = int64(len(item.Sitelinks))
	for _, a := range item.Aliases {
		c["terms"] += int64(len(a))
	}
	for _, claims := range item.Claims {
		for _, cl := range claims {
			c["statements"]++
			c["references"] += int64(len(cl.References))
			c["qualifier_properties"] += int64(len(cl.Qualifiers))
		}
	}
	h := sha256.Sum256(line)
	return c, hex.EncodeToString(h[:]), nil
}

type Part struct {
	Dir, Input string
	Counts     Counts
	Hashes     []string
}

func partition(ctx context.Context, input, work string, c *Config) ([]Part, Counts, []string, error) {
	f, e := os.Open(input)
	if e != nil {
		return nil, nil, nil, e
	}
	defer f.Close()
	z, e := zstd.NewReader(f, zstd.WithDecoderConcurrency(1))
	if e != nil {
		return nil, nil, nil, e
	}
	defer z.Close()
	reader := bufio.NewReaderSize(z, 1024*1024)
	var parts []Part
	var current *os.File
	var writer *bufio.Writer
	var size int64
	closePart := func() error {
		if current == nil {
			return nil
		}
		if e := writer.Flush(); e != nil {
			return e
		}
		if e := current.Sync(); e != nil {
			return e
		}
		e := current.Close()
		current = nil
		return e
	}
	defer func() {
		if current != nil {
			current.Close()
		}
	}()
	for {
		line, re := reader.ReadBytes('\n')
		if re != nil && re != io.EOF {
			return nil, nil, nil, re
		}
		line = bytes.TrimSpace(line)
		if len(line) > 0 {
			if current == nil {
				dir := filepath.Join(work, fmt.Sprintf("part-%04d", len(parts)))
				if e = os.MkdirAll(dir, 0750); e != nil {
					return nil, nil, nil, e
				}
				p := Part{Dir: dir, Input: filepath.Join(dir, "input.ndjson")}
				parts = append(parts, p)
				current, e = os.OpenFile(p.Input, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0640)
				if e != nil {
					return nil, nil, nil, e
				}
				writer = bufio.NewWriterSize(current, 1024*1024)
				size = 0
			}
			if _, e = writer.Write(line); e != nil {
				return nil, nil, nil, e
			}
			if e = writer.WriteByte('\n'); e != nil {
				return nil, nil, nil, e
			}
			size += int64(len(line) + 1)
			if size >= c.PartitionBytes {
				if e = closePart(); e != nil {
					return nil, nil, nil, e
				}
			}
		}
		if re == io.EOF {
			break
		}
		if e = ctx.Err(); e != nil {
			return nil, nil, nil, e
		}
	}
	if e = closePart(); e != nil {
		return nil, nil, nil, e
	}
	if len(parts) == 0 {
		return nil, nil, nil, errors.New("empty shard")
	}
	// Parallel Go source audits are globally bounded independently of SQL workers.
	var wg sync.WaitGroup
	errch := make(chan error, len(parts))
	for i := range parts {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			if e := acquire(ctx, c.auditSlots, 1); e != nil {
				errch <- e
				return
			}
			defer func() { <-c.auditSlots }()
			p := &parts[i]
			p.Counts = newCounts()
			file, e := os.Open(p.Input)
			if e != nil {
				errch <- e
				return
			}
			defer file.Close()
			r := bufio.NewReaderSize(file, 1024*1024)
			for {
				line, re := r.ReadBytes('\n')
				if re != nil && re != io.EOF {
					errch <- re
					return
				}
				line = bytes.TrimSpace(line)
				if len(line) > 0 {
					counts, hash, e := inspect(line)
					if e != nil {
						errch <- e
						return
					}
					p.Counts.add(counts)
					p.Hashes = append(p.Hashes, hash)
				}
				if re == io.EOF {
					break
				}
			}
		}(i)
	}
	wg.Wait()
	close(errch)
	for e := range errch {
		if e != nil {
			return nil, nil, nil, e
		}
	}
	total := newCounts()
	var hashes []string
	for _, p := range parts {
		total.add(p.Counts)
		hashes = append(hashes, p.Hashes...)
	}
	return parts, total, hashes, nil
}
func buildPart(ctx context.Context, p Part, c *Config) error {
	script := settings(c, p.Dir, 1) + "CREATE TEMP TABLE raw AS SELECT json_extract_string(json,'$.id') AS entity_id,json_extract_string(json,'$.type') AS entity_type,CAST(json AS VARCHAR) AS raw_json FROM read_ndjson_objects(" + literal(p.Input) + ",maximum_object_size=268435456,ignore_errors=false);\n"
	script += "CREATE TEMP TABLE fields AS SELECT entity_id,json_extract(raw_json,'$.labels') AS labels,json_extract(raw_json,'$.descriptions') AS descriptions,json_extract(raw_json,'$.aliases') AS aliases,json_extract(raw_json,'$.sitelinks') AS sitelinks,json_extract(raw_json,'$.claims') AS claims FROM raw;\n"
	script += "CREATE TEMP TABLE claim_groups AS SELECT r.entity_id,p.key AS property_id,p.value AS claims FROM fields r,LATERAL json_each(r.claims) p;\n"
	for _, table := range tables {
		script += "COPY (" + tableSQL[table] + ") TO " + literal(filepath.Join(p.Dir, table+".parquet")) + " (FORMAT PARQUET,COMPRESSION ZSTD,ROW_GROUP_SIZE 16384);\n"
		script += "CREATE VIEW " + table + " AS SELECT * FROM read_parquet(" + literal(filepath.Join(p.Dir, table+".parquet")) + ");\n"
	}
	script += countAuditSQL(p.Dir)
	if e := c.sql(ctx, p.Dir, ":memory:", script, 1); e != nil {
		return e
	}
	counts, hashes, e := readAudit(p.Dir)
	if e != nil {
		return e
	}
	if !reflect.DeepEqual(counts, p.Counts) || multi(hashes) != multi(p.Hashes) {
		return errors.New("Go/source versus persisted partition audit mismatch")
	}
	return nil
}
func build(ctx context.Context, sourceDir, output, snapshot, verification string, c *Config) (Result, error) {
	var empty Result
	var source struct {
		Size   int64   `json:"source_size"`
		Mtime  int64   `json:"source_mtime_ns"`
		Shards []Shard `json:"shards"`
	}
	if e := readJSON(filepath.Join(sourceDir, "manifest.json"), &source); e != nil {
		return empty, e
	}
	if len(source.Shards) != 1 {
		return empty, errors.New("one committed source shard required")
	}
	var verified struct {
		Status string `json:"status"`
		Source struct {
			Size  int64 `json:"size_bytes"`
			Mtime int64 `json:"mtime_ns"`
		} `json:"source"`
	}
	if e := readJSON(verification, &verified); e != nil {
		return empty, e
	}
	if verified.Status != "checksum_verified" || verified.Source.Size != source.Size || verified.Source.Mtime != source.Mtime {
		return empty, errors.New("source verification mismatch")
	}
	input, e := safeJoin(sourceDir, source.Shards[0].File)
	if e != nil {
		return empty, e
	}
	if e = os.Mkdir(output, 0750); e != nil {
		return empty, e
	}
	start := time.Now()
	work := filepath.Join(output, "work")
	if e = os.Mkdir(work, 0750); e != nil {
		return empty, e
	}
	parts, counts, hashes, e := partition(ctx, input, work, c)
	if e != nil {
		return empty, e
	}
	if counts["entities"] != source.Shards[0].Count || multi(hashes) != source.Shards[0].Hash {
		return empty, errors.New("original Go framer commitment mismatch")
	}
	var wg sync.WaitGroup
	errch := make(chan error, len(parts))
	for _, part := range parts {
		wg.Add(1)
		go func(p Part) { defer wg.Done(); errch <- buildPart(ctx, p, c) }(part)
	}
	wg.Wait()
	close(errch)
	for e := range errch {
		if e != nil {
			return empty, e
		}
	}
	script := settings(c, work, c.MergeThreads)
	files := map[string]FileInfo{}
	for _, table := range tables {
		dir := filepath.Join(output, table)
		if e = os.Mkdir(dir, 0750); e != nil {
			return empty, e
		}
		var paths []string
		for _, p := range parts {
			paths = append(paths, literal(filepath.Join(p.Dir, table+".parquet")))
		}
		target := filepath.Join(dir, "part-000000.parquet")
		order := "entity_id"
		if table == "statements" {
			order = "property_id,target_entity_id,entity_id"
		}
		script += "COPY (SELECT * FROM read_parquet([" + strings.Join(paths, ",") + "]) ORDER BY " + order + ") TO " + literal(target+".partial") + " (FORMAT PARQUET,COMPRESSION ZSTD,ROW_GROUP_SIZE 16384);\nCREATE VIEW " + table + " AS SELECT * FROM read_parquet(" + literal(target+".partial") + ");\n"
	}
	script += countAuditSQL(work)
	if e = c.sql(ctx, filepath.Join(work, "merge"), ":memory:", script, c.MergeThreads); e != nil {
		return empty, e
	}
	actual, persisted, e := readAudit(work)
	if e != nil {
		return empty, e
	}
	if !reflect.DeepEqual(actual, counts) || multi(persisted) != source.Shards[0].Hash {
		return empty, errors.New("merged persisted byte/count audit mismatch")
	}
	for _, table := range tables {
		target := filepath.Join(output, table, "part-000000.parquet")
		f, e := os.Open(target + ".partial")
		if e != nil {
			return empty, e
		}
		e = f.Sync()
		f.Close()
		if e != nil {
			return empty, e
		}
		if e = os.Rename(target+".partial", target); e != nil {
			return empty, e
		}
		if e = syncDir(filepath.Dir(target)); e != nil {
			return empty, e
		}
		sha, e := hashFile(target)
		if e != nil {
			return empty, e
		}
		stat, _ := os.Stat(target)
		files[table] = FileInfo{File: table + "/part-000000.parquet", SHA: sha, Bytes: stat.Size()}
	}
	inputHash, e := hashFile(input)
	if e != nil {
		return empty, e
	}
	sourceHash, e := hashFile(filepath.Join(sourceDir, "manifest.json"))
	if e != nil {
		return empty, e
	}
	exe, _ := os.Executable()
	builderHash, e := hashFile(exe)
	if e != nil {
		return empty, e
	}
	var verifiedRaw json.RawMessage
	if e = readJSON(verification, &verifiedRaw); e != nil {
		return empty, e
	}
	report := map[string]any{"format_version": 1, "backend": "lossless_sharded_parquet_experimental_v1", "implementation": protocol, "snapshot_id": snapshot, "scan_complete": false, "source_manifest_sha256": sourceHash, "source_verification": verifiedRaw, "builder_sha256": builderHash, "duckdb_version": "2.0.0", "counts": counts, "raw_byte_audit_passed": true, "projection_counts_audit_passed": true, "wall_seconds_including_audit": time.Since(start).Seconds(), "partition_count": len(parts), "sql_worker_budget": c.SQLWorkers, "shards": []any{map[string]any{"input": source.Shards[0], "input_sha256": inputHash, "files": files, "counts": counts}}, "publication_allowed": false, "layout": "per-input-shard sorted by entity_id; statements by property,target,entity"}
	if e = atomicJSON(filepath.Join(output, "manifest.json"), report); e != nil {
		return empty, e
	}
	// Only our generated work is retired, after the durable final commitment.
	if e = os.RemoveAll(work); e != nil {
		return empty, e
	}
	var result Result
	e = readJSON(filepath.Join(output, "manifest.json"), &result)
	return result, e
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: query-space-go build|run|finalize|audit [flags]")
		os.Exit(2)
	}
	mode := os.Args[1]
	f := flag.NewFlagSet(mode, flag.ExitOnError)
	c := Config{}
	f.StringVar(&c.DuckDB, "duckdb", "", "pinned DuckDB 2.0.0 executable")
	f.Uint64Var(&c.OpenFiles, "open-files", 65536, "per-process soft file descriptor limit; never changes system limits")
	f.StringVar(&c.FramerOverride, "framer-override", "", "explicit replacement Go framer; binary hash recorded separately")
	f.IntVar(&c.CPU, "cpu-budget", 44, "logical CPU budget (at least 90% of 48 cores)")
	f.IntVar(&c.SQLWorkers, "sql-workers", 32, "global concurrent one-thread partition SQL slots")
	f.IntVar(&c.AuditWorkers, "audit-workers", 4, "global Go source audit workers")
	f.IntVar(&c.BatchWorkers, "batch-workers", 6, "concurrent source shards")
	f.IntVar(&c.MergeThreads, "merge-threads", 4, "SQL slots reserved per merge")
	f.Int64Var(&c.PartitionBytes, "partition-bytes", 64*1024*1024, "bounded uncompressed partition size")
	f.StringVar(&c.Memory, "memory-limit", "8GB", "per-SQL-process memory ceiling")
	source := f.String("source-dir", "", "one-shard framing input directory")
	output := f.String("output", "", "private output directory")
	snapshot := f.String("snapshot-id", "", "source snapshot")
	verification := f.String("verification-report", "", "verified local source manifest")
	framerPID := f.Int("adopt-framer-pid", 0, "adopt running original Go framer, never reread BZ2")
	reserve := f.Uint64("reserve-bytes", 100*1024*1024*1024, "free NVMe reserve")
	f.Parse(os.Args[2:])
	if c.OpenFiles == 0 {
		fmt.Fprintln(os.Stderr, "open-files must be positive")
		os.Exit(2)
	}
	if c.DuckDB == "" || *output == "" || c.CPU < 1 || c.CPU > runtime.NumCPU() || c.SQLWorkers < 1 || c.AuditWorkers < 1 || c.MergeThreads < 1 || c.MergeThreads > c.SQLWorkers || c.BatchWorkers < 1 || c.PartitionBytes < 1 {
		fmt.Fprintln(os.Stderr, "invalid configuration")
		os.Exit(2)
	}
	version, e := exec.Command(c.DuckDB, "--version").Output()
	if e != nil || !strings.HasPrefix(string(version), "v2.0.0 ") {
		fmt.Fprintln(os.Stderr, "DuckDB 2.0.0 required")
		os.Exit(2)
	}
	runtime.GOMAXPROCS(c.CPU)
	if e = raiseOpenFiles(c.OpenFiles); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(2)
	}
	c.slots = make(chan struct{}, c.SQLWorkers)
	c.auditSlots = make(chan struct{}, c.AuditWorkers)
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	if mode == "build" {
		if *source == "" || *snapshot == "" || *verification == "" {
			e = errors.New("source-dir, snapshot-id and verification-report required")
		} else {
			_, e = build(ctx, *source, *output, *snapshot, *verification, &c)
		}
	} else if mode == "run" {
		e = run(ctx, *output, *framerPID, *reserve, &c)
	} else if mode == "audit" {
		e = auditCompletion(ctx, *output, &c)
	} else if mode == "finalize" {
		e = finalizeExisting(ctx, *output, &c)
	} else {
		e = errors.New("unknown mode")
	}
	if e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
