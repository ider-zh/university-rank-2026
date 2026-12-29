CREATE TABLE subclass_edges AS
SELECT entity_id AS child_qid,target_entity_id AS parent_qid,statement_id,statement_ordinal,rank,snaktype
FROM wd.statements WHERE property_id='P279';
CREATE TABLE instance_type_counts AS
SELECT target_entity_id AS class_qid,
count(*) FILTER(WHERE rank IN ('normal','preferred')) AS active_instances,
count(*) FILTER(WHERE rank='deprecated') AS deprecated_instances
FROM wd.statements WHERE property_id='P31' AND snaktype='value' AND target_entity_id IS NOT NULL
GROUP BY target_entity_id;
