// Local lossless Wikidata framing. No source fields are reserialized or removed.
package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"time"

	"github.com/cosnicolaou/pbzip2"
	"github.com/klauspost/compress/zstd"
)

var recoveryAfter string
var recoveryStart int64
var recoveryVerification string

// Optional future-run setting. Zero keeps the original serial implementation;
// existing running executables are never changed by adding this source option.
var entityWorkers int

type Shard struct {
	File  string `json:"file"`
	Count int    `json:"count"`
	Bytes int64  `json:"uncompressed_bytes"`
	Hash  string `json:"entity_multiset_sha256"`
}

// Hash every original object, then hash the sorted digests (multiplicity retained).
func multiset(hashes []string) string {
	sort.Strings(hashes)
	h := sha256.New()
	for _, s := range hashes {
		io.WriteString(h, s+"\n")
	}
	return hex.EncodeToString(h.Sum(nil))
}

func convert(input, output string, limit int, shardBytes int64, workers int) (err error) {
	return convertStream(input, output, limit, shardBytes, workers, false, false, 2)
}

func convertStream(input, output string, limit int, shardBytes int64, workers int, streaming, resume bool, maxPending int) (err error) {
	before, err := os.Stat(input)
	if err != nil {
		return err
	}
	if err = os.Mkdir(output, 0750); err != nil && !(resume && os.IsExist(err)) {
		return err
	}
	identity := map[string]any{"source_size": before.Size(), "source_mtime_ns": before.ModTime().UnixNano(), "source_path": input, "shard_bytes": shardBytes, "limit": limit}
	identityBytes, _ := json.Marshal(identity)
	identityPath := filepath.Join(output, "source.json")
	if old, e := os.ReadFile(identityPath); e == nil {
		if !bytes.Equal(old, identityBytes) {
			return fmt.Errorf("resume source/config mismatch")
		}
	} else if err = os.WriteFile(identityPath, identityBytes, 0640); err != nil {
		return err
	}
	f, err := os.Open(input)
	if err != nil {
		return err
	}
	defer f.Close()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	var decoder io.Reader
	var recovered []Shard
	var anchorComma bool
	if recoveryAfter != "" {
		decoder, recovered, anchorComma, err = recoverSource(ctx, f, output, recoveryAfter, recoveryStart, recoveryVerification, workers)
		if err != nil {
			return err
		}
	} else {
		decoder = pbzip2.NewReader(ctx, f, pbzip2.DecompressionOptions(pbzip2.BZConcurrency(workers)))
	}
	reader := bufio.NewReaderSize(decoder, 1024*1024)
	var file *os.File
	var enc *zstd.Encoder
	var shards []Shard
	var waiting []string
	var hashes []string
	var validators *entityValidators
	var audit *entityAudit
	if entityWorkers > 0 {
		validators = newEntityValidators(entityWorkers, 1024*1024*1024)
		defer validators.close()
	}
	var current Shard
	var reused bool
	opened, closed, previousComma, hasEntity := false, false, false, false
	complete, count, ordinal := false, 0, 0
	if len(recovered) > 0 {
		shards = append(shards, recovered...)
		ordinal = len(recovered)
		for _, shard := range recovered {
			count += shard.Count
		}
		opened, hasEntity, previousComma = true, true, anchorComma
	}
	defer func() {
		if enc != nil {
			enc.Close()
		}
		if file != nil {
			file.Close()
		}
	}()
	finish := func() error {
		if current.Count == 0 {
			return nil
		}
		if validators != nil {
			var e error
			hashes, e = audit.wait()
			if e != nil {
				return e
			}
		}
		current.Hash = multiset(hashes)
		if reused {
			old, e := os.ReadFile(filepath.Join(output, current.File+".json"))
			if e != nil {
				return e
			}
			var prior Shard
			if e = json.Unmarshal(old, &prior); e != nil {
				return e
			}
			if prior != current {
				return fmt.Errorf("replayed shard commitment mismatch")
			}
		} else {
			if e := enc.Close(); e != nil {
				return e
			}
			enc = nil
			if e := file.Sync(); e != nil {
				return e
			}
			if e := file.Close(); e != nil {
				return e
			}
			file = nil
			if e := os.Rename(filepath.Join(output, current.File+".partial"), filepath.Join(output, current.File)); e != nil {
				return e
			}
			if streaming {
				payload, _ := json.Marshal(current)
				tmp := filepath.Join(output, current.File+".json.partial")
				if e := os.WriteFile(tmp, payload, 0640); e != nil {
					return e
				}
				if e := os.Rename(tmp, filepath.Join(output, current.File+".json")); e != nil {
					return e
				}
			}
		}
		shards = append(shards, current)
		if streaming {
			waiting = append(waiting, current.File)
		}
		hashes = nil
		current = Shard{}
		if streaming {
			for {
				remaining := waiting[:0]
				for _, name := range waiting {
					if _, e := os.Stat(filepath.Join(output, name+".ack")); os.IsNotExist(e) {
						remaining = append(remaining, name)
					} else if e != nil {
						return e
					}
				}
				waiting = remaining
				if len(waiting) < maxPending {
					break
				}
				time.Sleep(time.Second)
			}
		}
		return nil
	}
	for {
		line, readErr := reader.ReadBytes('\n') // No Scanner token-size ceiling.
		if readErr != nil && readErr != io.EOF {
			return fmt.Errorf("decompression failed: %w", readErr)
		}
		line = bytes.TrimSpace(line)
		if len(line) > 0 {
			if closed {
				return fmt.Errorf("content after closing array")
			}
			if !opened {
				if bytes.Equal(line, []byte("[]")) {
					opened = true
					closed = true
				} else if bytes.Equal(line, []byte("[")) {
					opened = true
				} else {
					return fmt.Errorf("missing array opening")
				}
			} else if bytes.Equal(line, []byte("]")) {
				if hasEntity && previousComma {
					return fmt.Errorf("trailing comma")
				}
				closed = true
			} else {
				if hasEntity && !previousComma {
					return fmt.Errorf("missing entity separator")
				}
				previousComma = line[len(line)-1] == ','
				if previousComma {
					line = bytes.TrimSpace(line[:len(line)-1])
				}
				var header struct {
					ID   string `json:"id"`
					Type string `json:"type"`
				}
				if len(line) == 0 || line[0] != '{' || (validators == nil && !json.Valid(line)) {
					return fmt.Errorf("invalid entity at ordinal %d", count+1)
				}
				if validators == nil {
					if e := json.Unmarshal(line, &header); e != nil || header.ID == "" || header.Type == "" {
						return fmt.Errorf("missing entity identity")
					}
				}
				if current.Count == 0 {
					if validators != nil {
						audit = &entityAudit{}
					}
					current = Shard{File: fmt.Sprintf("part-%06d.ndjson.zst", ordinal)}
					ordinal++
					_, metaErr := os.Stat(filepath.Join(output, current.File+".json"))
					reused = resume && metaErr == nil
					if !reused {
						// Only a generated uncommitted partial in this new/private space is replaced.
						if resume {
							if e := os.Remove(filepath.Join(output, current.File+".partial")); e != nil && !os.IsNotExist(e) {
								return e
							}
						}
						file, err = os.OpenFile(filepath.Join(output, current.File+".partial"), os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0640)
						if err != nil {
							return err
						}
						enc, err = zstd.NewWriter(file, zstd.WithEncoderConcurrency(workers))
						if err != nil {
							return err
						}
					}
				}
				if !reused {
					if _, err = enc.Write(line); err != nil {
						return err
					}
					if _, err = enc.Write([]byte("\n")); err != nil {
						return err
					}
				}
				if validators != nil {
					validators.submit(audit, line)
				} else {
					digest := sha256.Sum256(line)
					hashes = append(hashes, hex.EncodeToString(digest[:]))
				}
				current.Count++
				current.Bytes += int64(len(line) + 1)
				count++
				hasEntity = true
				if current.Bytes >= shardBytes {
					if err = finish(); err != nil {
						return err
					}
				}
				if limit > 0 && count >= limit {
					break
				}
			}
		}
		if readErr == io.EOF {
			if !opened || !closed {
				return fmt.Errorf("incomplete source array")
			}
			complete = true
			break
		}
	}
	if err = finish(); err != nil {
		return err
	}
	after, err := os.Stat(input)
	if err != nil {
		return err
	}
	if before.Size() != after.Size() || !before.ModTime().Equal(after.ModTime()) {
		return fmt.Errorf("source changed")
	}
	manifest := map[string]any{"format_version": 1, "source_size": before.Size(), "source_mtime_ns": before.ModTime().UnixNano(), "entities": count, "scan_complete": complete, "bounded_limit": limit, "publication_allowed": false, "shards": shards, "created_at": time.Now().UTC(), "raw_preservation": "original object bytes, outer whitespace and array separators excluded"}
	if recoveryAfter != "" {
		manifest["recovery_record"] = "recovery.json"
		manifest["recovery_stream_crc_verified"] = complete
		if raw, e := os.ReadFile(filepath.Join(output, "recovery.json")); e == nil {
			h := sha256.Sum256(raw)
			manifest["recovery_sha256"] = hex.EncodeToString(h[:])
		} else {
			return e
		}
	}
	payload, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return err
	}
	tmp := filepath.Join(output, "manifest.json.partial")
	if err = os.WriteFile(tmp, payload, 0640); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(output, "manifest.json"))
}

func main() {
	input := flag.String("input", "", "local dump.bz2")
	output := flag.String("output", "", "new private output directory")
	limit := flag.Int("max-entities", 0, "all entity types; zero means full scan")
	shard := flag.Int64("shard-bytes", 512*1024*1024, "uncompressed target")
	workers := flag.Int("workers", 8, "decompressor and encoder concurrency")
	streaming := flag.Bool("stream", false, "publish ready shard metadata with consumer backpressure")
	resume := flag.Bool("resume", false, "replay input and verify existing shard commitments")
	maxPending := flag.Int("max-pending", 6, "maximum unacknowledged ready shards")
	flag.StringVar(&recoveryAfter, "recover-after-shard", "", "explicit verified shard-boundary recovery; original source remains local")
	flag.Int64Var(&recoveryStart, "recovery-scan-start", 0, "approximate compressed read threshold, strictly before anchor; prefix is scanned without decompression")
	flag.StringVar(&recoveryVerification, "verification-report", "", "required checksum-verified source report for recovery")
	flag.IntVar(&entityWorkers, "entity-workers", 0, "optional bounded parallel JSON validation and hashing; writer order unchanged")
	flag.Parse()
	if *input == "" || *output == "" || *limit < 0 || *shard <= 0 || *workers <= 0 || *maxPending <= 0 || entityWorkers < 0 || (*resume && !*streaming) {
		fmt.Fprintln(os.Stderr, "invalid arguments")
		os.Exit(2)
	}
	if recoveryAfter != "" && (!*resume || recoveryVerification == "" || recoveryStart < 0) {
		fmt.Fprintln(os.Stderr, "recovery requires resume and source verification")
		os.Exit(2)
	}
	if err := convertStream(*input, *output, *limit, *shard, *workers, *streaming, *resume, *maxPending); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
