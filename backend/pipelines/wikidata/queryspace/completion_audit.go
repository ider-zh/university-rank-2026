//go:build linux

package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"time"
)

// auditCompletion binds the finished dataset and commit chain, then independently
// checks the persisted native views and sampled original bytes. Complete per-file
// checksums were already verified by each batch commit; this is not a second
// full 200+ GB checksum pass and its report states that limitation explicitly.
func auditCompletion(ctx context.Context, root string, c *Config) error {
	root, e := filepath.Abs(root)
	if e != nil {
		return e
	}
	var status struct {
		Status string `json:"status"`
	}
	if e = readJSON(filepath.Join(root, "status.json"), &status); e != nil {
		return e
	}
	if status.Status != "complete" {
		return errors.New("completion audit requires successful final status")
	}
	var final struct {
		Complete      bool   `json:"scan_complete"`
		Snapshot      string `json:"snapshot_id"`
		Counts        Counts `json:"counts"`
		Batches       int    `json:"batch_count"`
		Raw           bool   `json:"raw_byte_audit_passed"`
		Projection    bool   `json:"projection_counts_audit_passed"`
		ConfigHash    string `json:"config_sha256"`
		MigrationHash string `json:"go_migration_sha256"`
		SourceHash    string `json:"source_manifest_sha256"`
	}
	if e = readJSON(filepath.Join(root, "manifest.json"), &final); e != nil {
		return e
	}
	if !final.Complete || !final.Raw || !final.Projection {
		return errors.New("incomplete source or failed final audit")
	}
	var source struct {
		Complete     bool    `json:"scan_complete"`
		Entities     int64   `json:"entities"`
		Shards       []Shard `json:"shards"`
		Recovery     string  `json:"recovery_record"`
		RecoveryHash string  `json:"recovery_sha256"`
		RecoveryCRC  bool    `json:"recovery_stream_crc_verified"`
	}
	sourcePath := filepath.Join(root, "ndjson", "manifest.json")
	if e = readJSON(sourcePath, &source); e != nil {
		return e
	}
	sha, e := hashFile(sourcePath)
	if e != nil {
		return e
	}
	if sha != final.SourceHash || !source.Complete || source.Entities != final.Counts["entities"] || len(source.Shards) != final.Batches {
		return errors.New("final framing commitment mismatch")
	}
	for name, want := range map[string]string{"campaign.json": final.ConfigHash, "campaign-go.json": final.MigrationHash} {
		got, e := hashFile(filepath.Join(root, name))
		if e != nil {
			return e
		}
		if got != want {
			return errors.New("configuration commitment mismatch: " + name)
		}
	}
	var campaign Campaign
	if e = readJSON(filepath.Join(root, "campaign.json"), &campaign); e != nil {
		return e
	}
	var verified struct {
		Status string `json:"status"`
		Source struct {
			Filename string `json:"filename"`
			Size     int64  `json:"size_bytes"`
			Mtime    int64  `json:"mtime_ns"`
			SHA      string `json:"sha256"`
		} `json:"source"`
	}
	if e = readJSON(campaign.Verification, &verified); e != nil {
		return e
	}
	stat, e := os.Stat(campaign.Dump)
	if e != nil {
		return e
	}
	if verified.Status != "checksum_verified" || len(verified.Source.SHA) != 64 || verified.Source.Filename != filepath.Base(campaign.Dump) || verified.Source.Size != stat.Size() || verified.Source.Mtime != stat.ModTime().UnixNano() {
		return errors.New("final source verification fingerprint mismatch")
	}
	var recoveryPrefix int
	if source.Recovery != "" {
		path, e := safeJoin(filepath.Join(root, "ndjson"), source.Recovery)
		if e != nil {
			return e
		}
		sha, e := hashFile(path)
		if e != nil {
			return e
		}
		if !source.RecoveryCRC || sha != source.RecoveryHash {
			return errors.New("recovery EOF CRC/record commitment mismatch")
		}
		var recovery struct {
			Prefix int    `json:"prefix_shards_reused"`
			SHA    string `json:"source_sha256"`
		}
		if e = readJSON(path, &recovery); e != nil {
			return e
		}
		if recovery.SHA != verified.Source.SHA {
			return errors.New("recovery source differs")
		}
		recoveryPrefix = recovery.Prefix
	}
	samples := map[int]bool{0: true, len(source.Shards) / 2: true, len(source.Shards) - 1: true}
	if recoveryPrefix > 0 {
		samples[recoveryPrefix-1] = true
		if recoveryPrefix < len(source.Shards) {
			samples[recoveryPrefix] = true
		}
	}
	totals := newCounts()
	var commitments []map[string]string
	previousBuilder := ""
	for index, shard := range source.Shards {
		if shard.File != fmt.Sprintf("part-%06d.ndjson.zst", index) {
			return errors.New("noncontiguous source shard sequence")
		}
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
		manifestHash, e := hashFile(filepath.Join(batch, "manifest.json"))
		if e != nil {
			return e
		}
		if ack.Input != shard || ack.Hash != manifestHash || !reflect.DeepEqual(ack.Counts, result.Counts) {
			return errors.New("final ack differs: " + name)
		}
		ackHash, e := hashFile(filepath.Join(root, "ndjson", shard.File+".ack"))
		if e != nil {
			return e
		}
		commitments = append(commitments, map[string]string{"batch": name, "manifest_sha256": manifestHash, "ack_sha256": ackHash})
		totals.add(result.Counts)
		var diagnostic struct {
			Builder string `json:"builder_sha256"`
		}
		if e = readJSON(filepath.Join(batch, "manifest.json"), &diagnostic); e != nil {
			return e
		}
		if diagnostic.Builder != previousBuilder {
			samples[index] = true
			if index > 0 {
				samples[index-1] = true
			}
			previousBuilder = diagnostic.Builder
		}
	}
	if !reflect.DeepEqual(totals, final.Counts) {
		return errors.New("final batch count aggregate differs")
	}
	dir := filepath.Join(root, "completion-audit-"+time.Now().UTC().Format("20060102T150405.000000000Z"))
	if e = os.Mkdir(dir, 0750); e != nil {
		return e
	}
	native := *c
	native.Memory = "256GB"
	native.ReadOnly = true
	native.slots = make(chan struct{}, c.CPU)
	script := settings(&native, dir, c.CPU)
	var selections []string
	for _, table := range tables {
		selections = append(selections, "(SELECT count(*) FROM "+table+") AS "+table)
	}
	selections = append(selections, "(SELECT count(DISTINCT entity_id) FROM entities) AS distinct_entity_ids")
	script += "COPY (SELECT " + strings.Join(selections, ",") + ") TO " + literal(filepath.Join(dir, "view-counts.json")) + " (FORMAT JSON,ARRAY true);\n"
	script += "COPY (SELECT entity_type,count(*) AS entities FROM entities GROUP BY entity_type ORDER BY entity_type) TO " + literal(filepath.Join(dir, "entity-types.json")) + " (FORMAT JSON,ARRAY true);\n"
	var indexes []int
	for index := range samples {
		indexes = append(indexes, index)
	}
	sort.Ints(indexes)
	var sampleSQL []string
	for _, index := range indexes {
		name := strings.TrimSuffix(source.Shards[index].File, ".ndjson.zst")
		path := filepath.Join(root, "batches", name, "entities", "part-000000.parquet")
		sampleSQL = append(sampleSQL, "(SELECT "+literal(name)+" AS batch,entity_id,entity_type,entity_sha256,sha256(raw_json) AS recomputed_sha256 FROM read_parquet("+literal(path)+") ORDER BY entity_id LIMIT 1)")
	}
	script += "COPY (" + strings.Join(sampleSQL, " UNION ALL ") + ") TO " + literal(filepath.Join(dir, "sampled-raw-hashes.json")) + " (FORMAT JSON,ARRAY true);\n"
	if e = native.sql(ctx, dir, filepath.Join(root, "query.duckdb"), script, c.CPU); e != nil {
		return e
	}
	var counts []Counts
	if e = readJSON(filepath.Join(dir, "view-counts.json"), &counts); e != nil {
		return e
	}
	if len(counts) != 1 {
		return errors.New("missing native view counts")
	}
	for _, table := range tables {
		if counts[0][table] != totals[table] {
			return errors.New("native view count differs: " + table)
		}
	}
	if counts[0]["distinct_entity_ids"] != totals["entities"] {
		return errors.New("native global duplicate IDs")
	}
	var hashes []struct {
		Batch      string `json:"batch"`
		ID         string `json:"entity_id"`
		Hash       string `json:"entity_sha256"`
		Recomputed string `json:"recomputed_sha256"`
	}
	if e = readJSON(filepath.Join(dir, "sampled-raw-hashes.json"), &hashes); e != nil {
		return e
	}
	if len(hashes) != len(indexes) {
		return errors.New("missing source-boundary sample")
	}
	for _, sample := range hashes {
		if sample.Hash != sample.Recomputed {
			return errors.New("sampled persisted original bytes changed")
		}
	}
	var types json.RawMessage
	if e = readJSON(filepath.Join(dir, "entity-types.json"), &types); e != nil {
		return e
	}
	originalHash, e := hashFile(filepath.Join(root, "manifest.json"))
	if e != nil {
		return e
	}
	exe, _ := os.Executable()
	auditorHash, e := hashFile(exe)
	if e != nil {
		return e
	}
	engineHash, e := hashFile(c.DuckDB)
	if e != nil {
		return e
	}
	binding, _ := json.Marshal(commitments)
	commitHash := sha256.Sum256(binding)
	var recoveryCRC any
	if source.Recovery != "" {
		recoveryCRC = source.RecoveryCRC
	}
	report := map[string]any{"audit_version": "go-completion-audit-v1", "snapshot_id": final.Snapshot, "status": "passed", "scan_complete": true, "source_sha256": verified.Source.SHA, "root_manifest_sha256": originalHash, "go_migration_sha256": final.MigrationHash, "source_manifest_sha256": final.SourceHash, "auditor_sha256": auditorHash, "duckdb_binary_sha256": engineHash, "counts": totals, "batch_count": len(source.Shards), "global_duplicate_entity_ids": int64(0), "entity_types": types, "metadata_and_ack_bindings_verified": true, "committed_file_sizes_verified": true, "all_parquet_file_checksums_recomputed": false, "checksum_scope": "Reused successful per-batch checksum evidence; final audit rechecks manifest/ack bindings, sizes, native view counts, uniqueness and sampled original-byte hashes.", "sampled_original_byte_hash_checks": hashes, "batch_commitment_sequence_sha256": hex.EncodeToString(commitHash[:]), "batch_commitment_sequence_encoding": "Go compact JSON array, in source shard order", "recovery_eof_crc_verified": recoveryCRC, "raw_sources_exported_or_published": false, "human_acceptance": nil, "publication_allowed": false, "completed_at": time.Now().UTC()}
	if e = atomicJSON(filepath.Join(dir, "batch-commitments.json"), commitments); e != nil {
		return e
	}
	if e = atomicJSON(filepath.Join(dir, "report.json"), report); e != nil {
		return e
	}
	files := map[string]string{}
	for _, name := range []string{"report.json", "batch-commitments.json", "view-counts.json", "entity-types.json", "sampled-raw-hashes.json"} {
		sha, e := hashFile(filepath.Join(dir, name))
		if e != nil {
			return e
		}
		files[name] = sha
	}
	if e = atomicJSON(filepath.Join(dir, "manifest.json"), map[string]any{"audit_version": "go-completion-audit-v1", "root_manifest_sha256": originalHash, "files": files, "human_acceptance": nil, "publication_allowed": false}); e != nil {
		return e
	}
	fmt.Println(filepath.Join(dir, "report.json"))
	return nil
}
