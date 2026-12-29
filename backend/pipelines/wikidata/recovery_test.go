package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"github.com/klauspost/compress/zstd"
	"io"
	"math/rand"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestVerifiedShardRecoveryAndCRCs(t *testing.T) {
	bz, e := exec.LookPath("bzip2")
	if e != nil {
		t.Skip("bzip2 fixture encoder required")
	}
	dir := t.TempDir()
	plain := filepath.Join(dir, "source.json")
	f, e := os.Create(plain)
	if e != nil {
		t.Fatal(e)
	}
	f.WriteString("[\n")
	rng := rand.New(rand.NewSource(7))
	payload := make([]byte, 1600)
	for n := 0; n < 1800; n++ {
		for i := range payload {
			payload[i] = 'a' + byte(rng.Intn(26))
		}
		comma := ","
		if n == 1799 {
			comma = ""
		}
		fmt.Fprintf(f, "{\"id\":\"Q%d\",\"type\":\"item\",\"extra\":\"%s\"}%s\n", n+1, payload, comma)
	}
	f.WriteString("]\n")
	f.Close()
	cmd := exec.Command(bz, "-k", plain)
	if b, e := cmd.CombinedOutput(); e != nil {
		t.Fatalf("%v %s", e, b)
	}
	dump := plain + ".bz2"
	stat, _ := os.Stat(dump)
	raw, _ := os.ReadFile(dump)
	hash := sha256.Sum256(raw)
	verification := filepath.Join(dir, "verification.json")
	b, _ := json.Marshal(map[string]any{"status": "checksum_verified", "source": map[string]any{"filename": filepath.Base(dump), "size_bytes": stat.Size(), "mtime_ns": stat.ModTime().UnixNano(), "sha256": hex.EncodeToString(hash[:])}})
	os.WriteFile(verification, b, 0640)
	output := filepath.Join(dir, "framed")
	if e = convertStream(dump, output, 1100, 65536, 4, true, false, 1000); e != nil {
		t.Fatal(e)
	}
	var prior struct {
		Shards []Shard `json:"shards"`
	}
	b, _ = os.ReadFile(filepath.Join(output, "manifest.json"))
	json.Unmarshal(b, &prior)
	os.Rename(filepath.Join(output, "manifest.json"), filepath.Join(output, "bounded-manifest.json"))
	// A bounded initial run has a different identity limit; this test switches
	// only that fixture setting. Production recovery keeps original limit=0.
	var identity map[string]any
	b, _ = os.ReadFile(filepath.Join(output, "source.json"))
	json.Unmarshal(b, &identity)
	identity["limit"] = 0
	b, _ = json.Marshal(identity)
	os.WriteFile(filepath.Join(output, "source.json"), b, 0640)
	recoveryAfter = prior.Shards[len(prior.Shards)-1].File
	recoveryStart = stat.Size() / 5
	recoveryVerification = verification
	defer func() { recoveryAfter = ""; recoveryStart = 0; recoveryVerification = "" }()
	if e = convertStream(dump, output, 0, 65536, 4, true, true, 1000); e != nil {
		t.Fatal(e)
	}
	var result struct {
		Complete bool    `json:"scan_complete"`
		Entities int     `json:"entities"`
		Shards   []Shard `json:"shards"`
	}
	b, _ = os.ReadFile(filepath.Join(output, "manifest.json"))
	json.Unmarshal(b, &result)
	if !result.Complete || result.Entities != 1800 {
		t.Fatalf("%+v", result)
	}
	for i, s := range prior.Shards {
		if s != result.Shards[i] {
			t.Fatal("prior commitment changed")
		}
	}
	// Independently decode every generated shard and compare the exact source ID
	// sequence, including the anchor boundary: no repeated or missing entity.
	var ids []string
	for _, s := range result.Shards {
		sf, e := os.Open(filepath.Join(output, s.File))
		if e != nil {
			t.Fatal(e)
		}
		z, e := zstd.NewReader(sf)
		if e != nil {
			t.Fatal(e)
		}
		data, e := io.ReadAll(z)
		if e != nil {
			t.Fatal(e)
		}
		z.Close()
		sf.Close()
		for _, line := range strings.Split(strings.TrimSpace(string(data)), "\n") {
			var entity struct {
				ID string `json:"id"`
			}
			if e = json.Unmarshal([]byte(line), &entity); e != nil {
				t.Fatal(e)
			}
			ids = append(ids, entity.ID)
		}
	}
	if len(ids) != 1800 {
		t.Fatal(len(ids))
	}
	for i, id := range ids {
		if id != fmt.Sprintf("Q%d", i+1) {
			t.Fatalf("boundary mismatch %d %s", i, id)
		}
	}
	// Changing a skipped-prefix block CRC must still fail at original stream EOS.
	corrupt := append([]byte(nil), raw...)
	corrupt[10] ^= 1
	bad := filepath.Join(dir, "bad.bz2")
	os.WriteFile(bad, corrupt, 0640)
	bf, _ := os.Open(bad)
	_, e = io.Copy(io.Discard, tailDecoder(context.Background(), bf, stat.Size()/2, 4))
	bf.Close()
	if e == nil {
		t.Fatal("corrupted prefix stream CRC accepted")
	}
}
