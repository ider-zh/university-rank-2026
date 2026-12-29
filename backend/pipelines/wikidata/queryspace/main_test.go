//go:build linux

package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/klauspost/compress/zstd"
)

func TestIndependentAuditPreservesAllStatementKinds(t *testing.T) {
	raw := []byte(`{"id":"Q1","type":"item","labels":{"zh":{"value":"历史校名"}},"aliases":{"zh":[{"value":"旧名"},{"value":"别名"}]},"sitelinks":{"zhwiki":{"title":"大学"}},"unknown":{"large":123456789012345678901234567890},"claims":{"P1":[{"rank":"deprecated","mainsnak":{"snaktype":"novalue"},"references":[{"snaks":{}}],"qualifiers":{"P2":[],"P3":[]}}, {"mainsnak":{"snaktype":"somevalue"}}]}}`)
	counts, hash, e := inspect(raw)
	if e != nil {
		t.Fatal(e)
	}
	expected := Counts{"entities": 1, "terms": 3, "sitelinks": 1, "statements": 2, "references": 1, "qualifier_properties": 2}
	if !reflect.DeepEqual(counts, expected) {
		t.Fatal(counts)
	}
	h := sha256.Sum256(raw)
	if hash != hex.EncodeToString(h[:]) {
		t.Fatal("raw bytes changed")
	}
	if _, _, e = inspect([]byte(`{"id":"Q1"}`)); e == nil {
		t.Fatal("missing type accepted")
	}
	if multi([]string{"a", "a", "b"}) == multi([]string{"a", "b"}) {
		t.Fatal("multiplicity lost")
	}
}
func TestPathsAndCorruptCommitRefused(t *testing.T) {
	root := t.TempDir()
	for _, name := range []string{"../source", "/etc/passwd", "a/../../source"} {
		if _, e := safeJoin(root, name); e == nil {
			t.Fatal(name)
		}
	}
	if _, e := safeJoin(root, "entities/part-000000.parquet"); e != nil {
		t.Fatal(e)
	}
	if e := atomicJSON(filepath.Join(root, "manifest.json"), map[string]any{"raw_byte_audit_passed": false}); e != nil {
		t.Fatal(e)
	}
	if _, e := verifyCommitted(root, Shard{}, true); e == nil {
		t.Fatal("failed audit accepted")
	}
}

func TestCompletionAuditRefusesIncompleteCampaign(t *testing.T) {
	dir := t.TempDir()
	if e := atomicJSON(filepath.Join(dir, "status.json"), map[string]any{"status": "running"}); e != nil {
		t.Fatal(e)
	}
	if e := auditCompletion(context.Background(), dir, &Config{}); e == nil {
		t.Fatal("partial campaign accepted by completion audit")
	}
}

func TestFinalizationRefusesIncompleteSource(t *testing.T) {
	dir := t.TempDir()
	os.Mkdir(filepath.Join(dir, "ndjson"), 0750)
	if e := atomicJSON(filepath.Join(dir, "ndjson", "manifest.json"), map[string]any{"scan_complete": false}); e != nil {
		t.Fatal(e)
	}
	if e := finalizeExisting(context.Background(), dir, &Config{}); e == nil {
		t.Fatal("partial source finalized")
	}
}

func TestLargeStatementArrayKeepsOrdinalsWithinOneGB(t *testing.T) {
	duck := os.Getenv("WIKIDATA_DUCKDB_CLI")
	if duck == "" {
		t.Skip("optional pinned DuckDB 2.0.0 CLI required")
	}
	dir := t.TempDir()
	claims := make([]map[string]any, 3000)
	for i := range claims {
		claims[i] = map[string]any{"id": fmt.Sprintf("Q1$s%d", i), "rank": "normal", "mainsnak": map[string]any{"snaktype": "value", "datatype": "wikibase-item", "property": "P50", "datavalue": map[string]any{"type": "wikibase-entityid", "value": map[string]any{"id": fmt.Sprintf("Q%d", i+2), "numeric-id": i + 2, "entity-type": "item"}}}, "references": []any{map[string]any{"snaks": map[string]any{}}}, "qualifiers": map[string]any{"P1": []any{}}}
	}
	raw, e := json.Marshal(map[string]any{"id": "Q1", "type": "item", "claims": map[string]any{"P50": claims}})
	if e != nil {
		t.Fatal(e)
	}
	counts, hash, e := inspect(raw)
	if e != nil {
		t.Fatal(e)
	}
	p := Part{Dir: dir, Input: filepath.Join(dir, "input.ndjson"), Counts: counts, Hashes: []string{hash}}
	if e = os.WriteFile(p.Input, append(raw, '\n'), 0640); e != nil {
		t.Fatal(e)
	}
	c := Config{DuckDB: duck, Memory: "1GB", slots: make(chan struct{}, 1)}
	if e = buildPart(context.Background(), p, &c); e != nil {
		t.Fatal(e)
	}
	script := settings(&c, dir, 1) + assertion("(SELECT count(*)=3000 AND min(statement_ordinal)=0 AND max(statement_ordinal)=2999 AND count(DISTINCT statement_ordinal)=3000 FROM read_parquet("+literal(filepath.Join(dir, "statements.parquet"))+"))", "statement array order changed")
	if e = c.sql(context.Background(), filepath.Join(dir, "ordinal-check"), ":memory:", script, 1); e != nil {
		t.Fatal(e)
	}
}
func TestBuildPartitionMergeAndAdoptCompletedCampaign(t *testing.T) {
	duck := os.Getenv("WIKIDATA_DUCKDB_CLI")
	if duck == "" {
		t.Skip("optional pinned DuckDB 2.0.0 CLI required")
	}
	root := t.TempDir()
	input := filepath.Join(root, "input")
	os.Mkdir(input, 0750)
	raw := []string{
		`{"id":"Q1","type":"item","labels":{"zh":{"language":"zh","value":"历史大学"}},"claims":{"P1":[{"id":"Q1$s","rank":"deprecated","mainsnak":{"snaktype":"somevalue","property":"P1","datatype":"string"},"references":[{"snaks":{}}],"qualifiers":{"P2":[]}}]},"future":{"huge":123456789012345678901234567890}}`,
		`{"id":"L1","type":"lexeme","lemmas":{"en":{"value":"word"}}}`, // No item/type filtering.
		`{"id":"Q2","type":"item","sitelinks":{"xxwiki":{"title":"多语言"}},"claims":{"P3":[{"rank":"normal","mainsnak":{"property":"P3","snaktype":"novalue"}}]}}`,
	}
	file, e := os.Create(filepath.Join(input, "part-000000.ndjson.zst"))
	if e != nil {
		t.Fatal(e)
	}
	enc, _ := zstd.NewWriter(file)
	var hashes []string
	var size int64
	for _, line := range raw {
		enc.Write([]byte(line + "\n"))
		_, hash, e := inspect([]byte(line))
		if e != nil {
			t.Fatal(e)
		}
		hashes = append(hashes, hash)
		size += int64(len([]byte(line)) + 1)
	}
	enc.Close()
	file.Close()
	shard := Shard{File: "part-000000.ndjson.zst", Count: 3, Bytes: size, Hash: multi(hashes)}
	dump := filepath.Join(root, "local.bz2")
	os.WriteFile(dump, []byte("local fingerprint fixture"), 0640)
	stat, _ := os.Stat(dump)
	verification := filepath.Join(root, "verification.json")
	sourceSHA, _ := hashFile(dump)
	atomicJSON(verification, map[string]any{"status": "checksum_verified", "source": map[string]any{"filename": filepath.Base(dump), "size_bytes": stat.Size(), "mtime_ns": stat.ModTime().UnixNano(), "sha256": sourceSHA}})
	atomicJSON(filepath.Join(input, "manifest.json"), map[string]any{"source_size": stat.Size(), "source_mtime_ns": stat.ModTime().UnixNano(), "shards": []Shard{shard}})
	c := Config{DuckDB: duck, CPU: 2, SQLWorkers: 2, AuditWorkers: 2, BatchWorkers: 2, MergeThreads: 2, PartitionBytes: 100, Memory: "1GB", slots: make(chan struct{}, 2), auditSlots: make(chan struct{}, 2)}
	output := filepath.Join(root, "batch")
	result, e := build(context.Background(), input, output, "fixture", verification, &c)
	if e != nil {
		t.Fatal(e)
	}
	expected := Counts{"entities": 3, "terms": 1, "sitelinks": 1, "statements": 2, "references": 1, "qualifier_properties": 1}
	if !reflect.DeepEqual(result.Counts, expected) {
		t.Fatal(result.Counts)
	}
	if _, e = verifyCommitted(output, shard, true); e != nil {
		t.Fatal(e)
	}
	// A completed source framing manifest supports finalization without a live framer.
	campaign := filepath.Join(root, "campaign")
	os.Mkdir(campaign, 0750)
	os.Mkdir(filepath.Join(campaign, "batches"), 0750)
	os.Mkdir(filepath.Join(campaign, "ndjson"), 0750)
	os.Rename(output, filepath.Join(campaign, "batches", "part-000000"))
	hash, _ := hashFile(filepath.Join(campaign, "batches", "part-000000", "manifest.json"))
	atomicJSON(filepath.Join(campaign, "ndjson", shard.File+".json"), shard)
	atomicJSON(filepath.Join(campaign, "ndjson", shard.File+".ack"), map[string]any{"input": shard, "output_manifest_sha256": hash, "counts": result.Counts})
	atomicJSON(filepath.Join(campaign, "ndjson", "manifest.json"), map[string]any{"entities": 3, "scan_complete": true, "shards": []Shard{shard}})
	atomicJSON(filepath.Join(campaign, "campaign.json"), Campaign{Dump: dump, Verification: verification, Snapshot: "fixture"})
	if e = run(context.Background(), campaign, 0, 0, &c); e != nil {
		t.Fatal(e)
	}
	var final struct {
		Complete bool   `json:"scan_complete"`
		Counts   Counts `json:"counts"`
	}
	if e = readJSON(filepath.Join(campaign, "manifest.json"), &final); e != nil {
		t.Fatal(e)
	}
	if !final.Complete || !reflect.DeepEqual(final.Counts, expected) {
		t.Fatal(final)
	}
	// Retry the catalog stage alone: no decoder and no Parquet rewrite.
	parquetTimes := map[string]int64{}
	for _, table := range tables {
		p := filepath.Join(campaign, "batches", "part-000000", table, "part-000000.parquet")
		st, _ := os.Stat(p)
		parquetTimes[p] = st.ModTime().UnixNano()
	}
	os.Remove(filepath.Join(campaign, "manifest.json"))
	atomicJSON(filepath.Join(campaign, "status.json"), map[string]any{"status": "failed", "counts": expected})
	if e = finalizeExisting(context.Background(), campaign, &c); e != nil {
		t.Fatal(e)
	}
	for p, before := range parquetTimes {
		st, _ := os.Stat(p)
		if st.ModTime().UnixNano() != before {
			t.Fatal("catalog-only retry rewrote Parquet")
		}
	}
	if e = auditCompletion(context.Background(), campaign, &c); e != nil {
		t.Fatal(e)
	}
	// Old commitments are reusable, but changed output is never silently accepted.
	parquet := filepath.Join(campaign, "batches", "part-000000", "entities", "part-000000.parquet")
	b, _ := os.ReadFile(parquet)
	b[len(b)/2] ^= 1
	os.WriteFile(parquet, b, 0640)
	if _, e = verifyCommitted(filepath.Dir(filepath.Dir(parquet)), shard, true); e == nil {
		t.Fatal("changed Parquet accepted")
	}
	var report map[string]json.RawMessage
	readJSON(filepath.Join(campaign, "manifest.json"), &report)
	if string(report["publication_allowed"]) != "false" {
		t.Fatal("publication gate")
	}
}
