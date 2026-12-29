//go:build linux

package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

func raiseOpenFiles(want uint64) error {
	var limits syscall.Rlimit
	if e := syscall.Getrlimit(syscall.RLIMIT_NOFILE, &limits); e != nil {
		return e
	}
	if limits.Cur < want && limits.Max < want {
		return fmt.Errorf("requested %d open files exceeds process hard limit %d", want, limits.Max)
	}
	if limits.Cur < want {
		limits.Cur = want
	}
	// Go raises its own limit at startup, but restores the original limit for
	// native children unless Setrlimit is explicitly called, even if already high.
	return syscall.Setrlimit(syscall.RLIMIT_NOFILE, &limits)
}
func openFileLimit() uint64 {
	var limits syscall.Rlimit
	if syscall.Getrlimit(syscall.RLIMIT_NOFILE, &limits) != nil {
		return 0
	}
	return limits.Cur
}

// Retry only catalog construction after a complete, CRC-verified source and
// durable batch commits. No decoder is spawned and no Parquet is rewritten.
func finalizeExisting(ctx context.Context, root string, c *Config) error {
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
		return errors.New("controller still owns the campaign")
	}
	if exists(filepath.Join(root, "manifest.json")) {
		return errors.New("query space already finalized; use audit")
	}
	var source struct {
		Complete bool   `json:"scan_complete"`
		Recovery string `json:"recovery_record"`
		CRC      bool   `json:"recovery_stream_crc_verified"`
	}
	if e = readJSON(filepath.Join(root, "ndjson", "manifest.json"), &source); e != nil {
		return e
	}
	if !source.Complete || (source.Recovery != "" && !source.CRC) {
		return errors.New("finalization requires complete source and verified recovery EOF CRC")
	}
	var config Campaign
	if e = readJSON(filepath.Join(root, "campaign.json"), &config); e != nil {
		return e
	}
	var verified struct {
		Status string `json:"status"`
		Source struct {
			Name  string `json:"filename"`
			Size  int64  `json:"size_bytes"`
			Mtime int64  `json:"mtime_ns"`
		} `json:"source"`
	}
	if e = readJSON(config.Verification, &verified); e != nil {
		return e
	}
	stat, e := os.Stat(config.Dump)
	if e != nil {
		return e
	}
	if verified.Status != "checksum_verified" || verified.Source.Name != filepath.Base(config.Dump) || verified.Source.Size != stat.Size() || verified.Source.Mtime != stat.ModTime().UnixNano() {
		return errors.New("source fingerprint changed before finalization")
	}
	if exists(filepath.Join(root, "go-final-audit")) {
		archive := filepath.Join(root, "failed-finalization", time.Now().UTC().Format("20060102T150405.000000000Z"))
		if e = os.MkdirAll(filepath.Dir(archive), 0750); e != nil {
			return e
		}
		if e = os.Rename(filepath.Join(root, "go-final-audit"), archive); e != nil {
			return e
		}
		var status json.RawMessage
		if e = readJSON(filepath.Join(root, "status.json"), &status); e == nil {
			if e = atomicJSON(filepath.Join(archive, "status-before-retry.json"), status); e != nil {
				return e
			}
		}
	}
	var status map[string]any
	if e = readJSON(filepath.Join(root, "status.json"), &status); e != nil {
		return e
	}
	status["status"] = "finalizing"
	status["updated_at_unix"] = float64(time.Now().UnixNano()) / 1e9
	status["open_file_soft_limit"] = openFileLimit()
	if e = atomicJSON(filepath.Join(root, "status.json"), status); e != nil {
		return e
	}
	if e = finalize(ctx, root, config, c); e != nil {
		status["status"] = "failed"
		status["updated_at_unix"] = float64(time.Now().UnixNano()) / 1e9
		atomicJSON(filepath.Join(root, "status.json"), status)
		return e
	}
	var final struct {
		Complete bool   `json:"scan_complete"`
		Counts   Counts `json:"counts"`
		Batches  int    `json:"batch_count"`
	}
	if e = readJSON(filepath.Join(root, "manifest.json"), &final); e != nil {
		return e
	}
	return atomicJSON(filepath.Join(root, "status.json"), map[string]any{"status": "complete", "implementation": protocol, "completed_batches": final.Batches, "counts": final.Counts, "scan_complete": final.Complete, "open_file_soft_limit": openFileLimit(), "updated_at_unix": float64(time.Now().UnixNano()) / 1e9, "publication_allowed": false})
}
