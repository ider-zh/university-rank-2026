//go:build linux

// Projection semantics match the audited predecessor. List expansion avoids
// correlated json_each carrying a full property array once per statement.
package main

var tableSQL = map[string]string{
	"entities":  "SELECT entity_id, entity_type,\n        json_extract_string(raw_json,'$.lastrevid') AS lastrevid,\n        json_extract_string(raw_json,'$.modified') AS modified,\n        sha256(raw_json) AS entity_sha256, raw_json FROM raw",
	"terms":     "SELECT r.entity_id, kinds.kind, term.key AS language,\n        0::BIGINT AS ordinal, json_extract_string(term.value,'$.value') AS text\n        FROM fields r, (VALUES ('label','labels'),('description','descriptions')) kinds(kind,field),\n        LATERAL json_each(CASE kinds.field WHEN 'labels' THEN r.labels ELSE r.descriptions END) term\n        UNION ALL SELECT r.entity_id,'alias',lang.key,CAST(a.key AS BIGINT),\n        json_extract_string(a.value,'$.value') FROM fields r,\n        LATERAL json_each(r.aliases) lang,\n        LATERAL json_each(lang.value) a",
	"sitelinks": "SELECT r.entity_id,s.key AS site_key,\n        json_extract_string(s.value,'$.title') AS title,\n        CAST(s.value AS VARCHAR) AS sitelink_json\n        FROM fields r,LATERAL json_each(r.sitelinks) s",
	"statements": `WITH claim_rows AS (
        SELECT entity_id, property_id,
            unnest(json_extract(claims,'$[*]')) AS claim,
            generate_subscripts(json_extract(claims,'$[*]'),1)-1 AS statement_ordinal
        FROM claim_groups)
        SELECT entity_id,property_id,CAST(statement_ordinal AS BIGINT) AS statement_ordinal,
            json_extract_string(claim,'$.id') AS statement_id,
            json_extract_string(claim,'$.rank') AS rank,
            json_extract_string(claim,'$.mainsnak.snaktype') AS snaktype,
            json_extract_string(claim,'$.mainsnak.datatype') AS datatype,
            json_extract_string(claim,'$.mainsnak.datavalue.value.id') AS target_entity_id,
            CAST(json_extract(claim,'$.mainsnak.datavalue') AS VARCHAR) AS datavalue_json,
            coalesce(json_array_length(json_extract(claim,'$.references')),0) AS reference_count,
            coalesce(json_array_length(json_keys(json_extract(claim,'$.qualifiers'))),0) AS qualifier_property_count
        FROM claim_rows`,
}
