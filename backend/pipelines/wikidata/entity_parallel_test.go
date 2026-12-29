package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/klauspost/compress/zstd"
)

func compressedFixture(t *testing.T, dir, name, source string) string {
	t.Helper()
	bz, e := exec.LookPath("bzip2")
	if e != nil {
		t.Skip("bzip2 fixture encoder required")
	}
	p := filepath.Join(dir, name)
	if e = os.WriteFile(p, []byte(source), 0640); e != nil {
		t.Fatal(e)
	}
	if b, e := exec.Command(bz, "-k", p).CombinedOutput(); e != nil {
		t.Fatalf("fixture: %v %s", e, b)
	}
	return p + ".bz2"
}
func TestParallelFramingMatchesSerialBytesAndRejectsInvalid(t *testing.T) {
	dir := t.TempDir()
	large := strings.Repeat("多语言", 100000)
	first := ` {"id":"Q1","type":"item","unknown":{"exact":123456789012345678901234567890,"text":"` + large + `"}}, `
	source := "[\n" + first + "\n" + `{"id":"L1","type":"lexeme","unknown":{"raw":"\\u4e2d"}},` + "\n" + `{"id":"Q2","type":"item","claims":{"P1":[{"rank":"deprecated","mainsnak":{"snaktype":"novalue"}}]}}` + "\n]\n"
	dump := compressedFixture(t, dir, "source.json", source)
	a, b := filepath.Join(dir, "serial"), filepath.Join(dir, "parallel")
	entityWorkers = 0
	if e := convertStream(dump, a, 0, 65536, 4, true, false, 100); e != nil {
		t.Fatal(e)
	}
	entityWorkers = 4
	defer func() { entityWorkers = 0 }()
	if e := convertStream(dump, b, 0, 65536, 4, true, false, 100); e != nil {
		t.Fatal(e)
	}
	type manifest struct {
		Entities int     `json:"entities"`
		Complete bool    `json:"scan_complete"`
		Shards   []Shard `json:"shards"`
	}
	var serial, parallel manifest
	raw, _ := os.ReadFile(filepath.Join(a, "manifest.json"))
	json.Unmarshal(raw, &serial)
	raw, _ = os.ReadFile(filepath.Join(b, "manifest.json"))
	json.Unmarshal(raw, &parallel)
	if !reflect.DeepEqual(serial, parallel) || !parallel.Complete || parallel.Entities != 3 {
		t.Fatalf("serial/parallel commitments differ: %+v %+v", serial, parallel)
	}
	for _, s := range serial.Shards {
		var raw [2][]byte
		for i, root := range []string{a, b} {
			f, e := os.Open(filepath.Join(root, s.File))
			if e != nil {
				t.Fatal(e)
			}
			z, e := zstd.NewReader(f)
			if e != nil {
				t.Fatal(e)
			}
			raw[i], e = io.ReadAll(z)
			z.Close()
			f.Close()
			if e != nil {
				t.Fatal(e)
			}
		}
		if !bytes.Equal(raw[0], raw[1]) {
			t.Fatal("parallel path changed original object bytes/order")
		}
	}
	for i, bad := range []string{`{"id":"Q1","type":"item","unknown":[1,]}`, `{"id":"Q1"}`, `{"id":"","type":"item"}`} {
		dump := compressedFixture(t, dir, "bad"+string(rune('a'+i))+".json", "[\n"+bad+"\n]\n")
		out := filepath.Join(dir, "bad-output"+string(rune('a'+i)))
		if e := convertStream(dump, out, 0, 65536, 4, true, false, 100); e == nil {
			t.Fatal("invalid object accepted")
		}
		if _, e := os.Stat(filepath.Join(out, "manifest.json")); !os.IsNotExist(e) {
			t.Fatal("invalid data received a final manifest")
		}
		metas, _ := filepath.Glob(filepath.Join(out, "*.ndjson.zst.json"))
		if len(metas) != 0 {
			t.Fatal("invalid data received a ready-shard commitment")
		}
	}
}
