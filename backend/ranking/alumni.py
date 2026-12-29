import polars as pl


def indegree(all_alumnus_person_df: pl.DataFrame, all_alumnus_person_union_df: pl.DataFrame) -> pl.DataFrame:
    _all_alumnus_person_union_df = all_alumnus_person_union_df.with_columns(
        in_degree = pl.col("en_in_degree").fill_null(0)  + pl.col("zh_in_degree").fill_null(0)
    ).select(
        "entity_id", "in_degree"
    )

    # here we join the in_degree of each person in wikidata
    _data_all_alumnus_person_df = all_alumnus_person_df.select(
        "entity_id", "educated_at"
    ).join(_all_alumnus_person_union_df, on="entity_id", how="left").with_columns(
        in_degree = pl.col("in_degree").fill_null(0)
    ).explode("educated_at").select(
        "entity_id", "educated_at", "in_degree"
    )

    return _data_all_alumnus_person_df


def statistics(_data_all_alumnus_person_df: pl.DataFrame) -> pl.DataFrame:
    univ_stats_all_df = _data_all_alumnus_person_df.group_by("educated_at").agg(
        count=pl.len(),
        count_in_degree_ge10=(pl.col("in_degree") >= 10).sum(),
        in_degree_total=pl.col("in_degree").sum(),
    )

    univ_h_indegree_df = _data_all_alumnus_person_df.group_by("educated_at").agg(
        w_index=(
            pl.int_range(1, pl.len() + 1) <= pl.col("in_degree").sort(descending=True)
        ).sum()
    )

    stats_df = univ_h_indegree_df.join(
        univ_stats_all_df, on="educated_at", how="left"
    )
    return stats_df
