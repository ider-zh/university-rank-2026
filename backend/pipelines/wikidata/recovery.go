package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"

	"github.com/cosnicolaou/pbzip2"
	"github.com/klauspost/compress/zstd"
)

// tailDecoder scans the compressed prefix without decoding it, validates the
// original stream CRC sequence, and decodes only blocks from the chosen threshold.
// The decompressor receives the suffix CRC while we independently check the
// original full CRC; per-block data CRC checks remain enabled in pbzip2.
func tailDecoder(ctx context.Context, f *os.File, threshold int64, workers int) io.Reader {
	pr, pw := io.Pipe()
	go func() {
		dc := pbzip2.NewDecompressor(ctx, pbzip2.BZConcurrency(workers))
		done := make(chan error, 1)
		go func() {
			sc := pbzip2.NewScanner(f)
			selected := false
			var originalCRC, tailCRC uint32
			var scanErr error
			for sc.Scan(ctx) {
				block := sc.Block()
				originalCRC = (originalCRC<<1 | originalCRC>>31) ^ block.CRC
				pos, e := f.Seek(0, io.SeekCurrent)
				if e != nil {
					scanErr = e
					break
				}
				if !selected && pos >= threshold {
					selected = true
				}
				if block.EOS && originalCRC != block.StreamCRC {
					scanErr = errors.New("original BZ2 stream CRC sequence mismatch")
					break
				}
				if selected {
					tailCRC = (tailCRC<<1 | tailCRC>>31) ^ block.CRC
					if block.EOS {
						block.StreamCRC = tailCRC
						tailCRC = 0
					}
					if e = dc.Append(block); e != nil {
						scanErr = e
						break
					}
				}
				if block.EOS {
					originalCRC = 0
				}
			}
			if scanErr == nil {
				scanErr = sc.Err()
			}
			if scanErr != nil {
				dc.Cancel(scanErr)
			}
			finishErr := dc.Finish()
			if scanErr == nil {
				scanErr = finishErr
			}
			done <- scanErr
		}()
		_, copyErr := io.Copy(pw, dc)
		scanErr := <-done
		if copyErr != nil {
			pw.CloseWithError(copyErr)
		} else {
			pw.CloseWithError(scanErr)
		}
	}()
	return pr
}

func recoverSource(ctx context.Context, f *os.File, output, after string, start int64, verification string, workers int) (io.Reader, []Shard, bool, error) {
	if filepath.Base(after) != after {
		return nil, nil, false, errors.New("recovery shard must be a basename")
	}
	var verified struct {
		Status string `json:"status"`
		Source struct {
			Name  string `json:"filename"`
			Size  int64  `json:"size_bytes"`
			Mtime int64  `json:"mtime_ns"`
			SHA   string `json:"sha256"`
		} `json:"source"`
	}
	b, e := os.ReadFile(verification)
	if e != nil {
		return nil, nil, false, e
	}
	if e = json.Unmarshal(b, &verified); e != nil {
		return nil, nil, false, e
	}
	stat, e := f.Stat()
	if e != nil {
		return nil, nil, false, e
	}
	if verified.Status != "checksum_verified" || verified.Source.Name != filepath.Base(f.Name()) || verified.Source.Size != stat.Size() || verified.Source.Mtime != stat.ModTime().UnixNano() || len(verified.Source.SHA) != 64 {
		return nil, nil, false, errors.New("recovery source fingerprint mismatch")
	}
	var shards []Shard
	for n := 0; ; n++ {
		name := fmt.Sprintf("part-%06d.ndjson.zst", n)
		var shard Shard
		b, e = os.ReadFile(filepath.Join(output, name+".json"))
		if e != nil {
			return nil, nil, false, e
		}
		if e = json.Unmarshal(b, &shard); e != nil {
			return nil, nil, false, e
		}
		if shard.File != name {
			return nil, nil, false, errors.New("recovery shard sequence mismatch")
		}
		shards = append(shards, shard)
		if name == after {
			break
		}
		if n > 1000000 {
			return nil, nil, false, errors.New("recovery anchor not found")
		}
	}
	// Check the entire last shard, then find its exact final original object in
	// the checksum-bound dump. Neither guessed QID order nor a byte estimate is
	// used as a resume boundary.
	anchorFile, e := os.Open(filepath.Join(output, after))
	if e != nil {
		return nil, nil, false, e
	}
	defer anchorFile.Close()
	z, e := zstd.NewReader(anchorFile, zstd.WithDecoderConcurrency(1))
	if e != nil {
		return nil, nil, false, e
	}
	defer z.Close()
	r := bufio.NewReaderSize(z, 1024*1024)
	var anchor []byte
	var hashes []string
	var count int
	var size int64
	for {
		line, re := r.ReadBytes('\n')
		if re != nil && re != io.EOF {
			return nil, nil, false, re
		}
		line = bytes.TrimSpace(line)
		if len(line) > 0 {
			h := sha256.Sum256(line)
			hashes = append(hashes, hex.EncodeToString(h[:]))
			count++
			size += int64(len(line) + 1)
			anchor = append(anchor[:0], line...)
		}
		if re == io.EOF {
			break
		}
	}
	last := shards[len(shards)-1]
	if count != last.Count || size != last.Bytes || multiset(hashes) != last.Hash {
		return nil, nil, false, errors.New("recovery anchor shard commitment mismatch")
	}
	decoded := bufio.NewReaderSize(tailDecoder(ctx, f, start, workers), 1024*1024)
	first := true
	for {
		line, re := decoded.ReadBytes('\n')
		if re != nil && re != io.EOF {
			return nil, nil, false, re
		}
		if first && start > 0 {
			first = false
			if re == io.EOF {
				return nil, nil, false, errors.New("anchor absent after threshold")
			}
			continue
		}
		first = false
		line = bytes.TrimSpace(line)
		comma := len(line) > 0 && line[len(line)-1] == ','
		if comma {
			line = bytes.TrimSpace(line[:len(line)-1])
		}
		if bytes.Equal(line, anchor) {
			exe, _ := os.Executable()
			binary, e := os.ReadFile(exe)
			if e != nil {
				return nil, nil, false, e
			}
			h := sha256.Sum256(binary)
			a := sha256.Sum256(anchor)
			record := map[string]any{"version": "verified-shard-boundary-recovery-v1", "source_sha256": verified.Source.SHA, "source_size": stat.Size(), "source_mtime_ns": stat.ModTime().UnixNano(), "anchor_shard": last, "anchor_entity_sha256": hex.EncodeToString(a[:]), "compressed_scan_threshold": start, "prefix_shards_reused": len(shards), "compressed_prefix_before_threshold_decompressed": false, "anchor_search_window_decompressed": true, "original_stream_crc_sequence_verification_required": true, "suffix_block_crc_checks_enabled": true, "framer_binary_sha256": hex.EncodeToString(h[:]), "created_at": time.Now().UTC(), "publication_allowed": false}
			payload, e := json.MarshalIndent(record, "", "  ")
			if e != nil {
				return nil, nil, false, e
			}
			path := filepath.Join(output, "recovery.json")
			if _, e = os.Stat(path); e == nil {
				return nil, nil, false, errors.New("existing recovery record must be archived explicitly")
			}
			if e = os.WriteFile(path+".partial", payload, 0640); e != nil {
				return nil, nil, false, e
			}
			rf, e := os.OpenFile(path+".partial", os.O_RDWR, 0640)
			if e != nil {
				return nil, nil, false, e
			}
			e = rf.Sync()
			rf.Close()
			if e != nil {
				return nil, nil, false, e
			}
			if e = os.Rename(path+".partial", path); e != nil {
				return nil, nil, false, e
			}
			return decoded, shards, comma, nil
		}
		if re == io.EOF {
			return nil, nil, false, errors.New("exact recovery anchor not found; no continuation committed")
		}
		if e = ctx.Err(); e != nil {
			return nil, nil, false, e
		}
	}
}
