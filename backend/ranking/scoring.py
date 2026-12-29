"""Reproduce the nine archived score inputs without running the notebook or its services."""
import argparse
from pathlib import Path

import polars as pl


SCORING_WEIGHTS = {
    "reputation": {
        "weight": 0.25,
        "sub_weights": {
            "university_influence": 0.80,  # 大学影响力（中英文 Wikipedia 被引用数）
            "influence_per_student": 0.20   # 大学影响力/学生数
        }
    },
    "academic": {
        "weight": 0.50,
        "sub_weights": {
            "pagerank": 0.20,               # Wikipedia PageRank
            "knowledge_complexity": 0.20,   # 知识复杂度
            "h_index": 0.20,                # OpenAlex h-index
            "nature_count": 0.20,           # Nature Index Count
            "nature_share": 0.20,           # Nature Index Share
            "academic_per_student": 0.20    # 学术能力/学生数
        }
    },
    "financial": {
        "weight": 0.10,
        "sub_weights": {
            "endowment": 0.20,              # 资金数
            "endowment_per_student": 0.80   # 资金数/学生数
        }
    },
    "faculty": {
        "weight": 0.05,
        "sub_weights": {
            "faculty_count": 0.80,          # 教师数
            "faculty_per_student": 0.20     # 教师数/学生数
        }
    },
    "alumnus": {
        "weight": 0.10,
        "sub_weights": {
            "notable_alumni_count": 0.50,   # 知名校友数（in_degree >= 10）
            "alumni_influence_total": 0.50, # 知名校友影响力（in_degree 总和）
            "alumnus_per_student": 0.20     # 校友影响力/学生数
        }
    }
}


def load_all_data(dist: Path):
    """加载所有需要的数据源"""


    step1_df = pl.read_parquet(
        dist / "university_candidate_data_union_20251201.parquet"
    ).select(
        "entity_id", "en_wiki_title", "en_in_degree", "zh_in_degree"
    )

    step2_df = pl.read_parquet(
        dist / "university_link_openalex_20251201.parquet"
    ).select(
        "entity_id", "h_index", "cited_by_count", "works_count"
    )

    step3_nces_df = pl.read_parquet(
        dist / "university_link_us_nces_20251201.parquet"
    ).select(
        "entity_id", "UGDS",  "ENDOWEND", pl.col("academics").struct.field("student_faculty_ratio").cast(pl.Float64)
    )

    step3_nature_df = pl.read_parquet(
        dist / "university_link_nature_index_20251201.parquet"
    )

    step3_times_df = pl.read_parquet(
        dist / "university_link_times_higher_education_20251201.parquet"
    ).select("entity_id", "stats_number_students", "stats_student_staff_ratio")

    step3_pagerank_df = pl.read_parquet(
        dist / "university_pagerank_and_more_stats_20251201.parquet"
    )

    step3_alumnus_stats_df = pl.read_parquet(
        dist / "university_alumnus_stats_20251201.parquet"
    ).rename({"educated_at": "entity_id"})

    step5_gaokao_stats_df = pl.read_parquet(
        dist / "gaokao_cn_stats_20251201.parquet"
    )

    step5_wiki_llm_df = pl.read_parquet(
        dist / "llm_extract_wiki_20251201.parquet"
    )

    return {
        "step1": step1_df,
        "step2": step2_df,
        "step3_nces": step3_nces_df,
        "step3_nature": step3_nature_df,
        "step3_times": step3_times_df,
        "step3_pagerank": step3_pagerank_df,
        "step3_alumnus_stats": step3_alumnus_stats_df,
        "step5_gaokao": step5_gaokao_stats_df,
        "step5_wiki_llm": step5_wiki_llm_df,
    }


def merge_and_standardize_data(data_dict):
    """合并所有数据源并进行标准化"""

    all_entity_ids = data_dict["step2"]["entity_id"].unique(maintain_order=True)

    base_df = pl.DataFrame({"entity_id": all_entity_ids})

    merged_df = base_df.join(
        data_dict["step1"], on="entity_id", how="left"
    ).join(
        data_dict["step2"], on="entity_id", how="left"
    ).join(
        data_dict["step3_nces"], on="entity_id", how="left"
    ).join(
        data_dict["step3_nature"], on="entity_id", how="left"
    ).join(
        data_dict["step3_times"], on="entity_id", how="left"
    ).join(
        data_dict["step3_pagerank"].select("entity_id", "pagerank", "knowledge_complexity"),
        on="entity_id", how="left"
    ).join(
        data_dict["step3_alumnus_stats"], on="entity_id", how="left"
    ).join(
        data_dict["step5_gaokao"].select("entity_id", "enroll_count"),
        on="entity_id", how="left"
    ).join(
        data_dict["step5_wiki_llm"], on="entity_id", how="left"
    )

    merged_df = merged_df.with_columns(
        student_count_wiki = pl.col("student_count"),
        student_count_times = pl.col("stats_number_students").str.replace_all(",", "").cast(pl.Int64),
        student_count_nces = pl.col("UGDS"),
        student_count_gaokao = pl.col("enroll_count")
    ).with_columns(
        student_count = pl.coalesce([
            pl.col("student_count_wiki"),
            pl.col("student_count_times"),
            pl.col("student_count_nces"),
            pl.col("student_count_gaokao")
        ])
    )

    merged_df = merged_df.with_columns(
        faculty_count_wiki = pl.col("faculty_count"),
        faculty_count_nces = pl.col("UGDS") / pl.col("student_faculty_ratio")
    ).with_columns(
        faculty_count = pl.coalesce([
            pl.col("faculty_count_wiki"),
            pl.col("faculty_count_nces")
        ])
    )

    merged_df = merged_df.with_columns(
        endowment_wiki = pl.col("endowment_usd"),
        endowment_nces = pl.col("ENDOWEND")
    ).with_columns(
        endowment = pl.coalesce([
            pl.col("endowment_wiki"),
            pl.col("endowment_nces")
        ])
    )

    merged_df = merged_df.with_columns(
        university_influence = pl.col("en_in_degree").fill_null(0) + pl.col("zh_in_degree").fill_null(0)
    )

    merged_df = merged_df.with_columns(
        student_count = pl.when(pl.col("student_count") == 0)
                            .then(1)
                            .otherwise(pl.col("student_count")),
        faculty_count = pl.when(pl.col("faculty_count") == 0)
                            .then(1)
                            .otherwise(pl.col("faculty_count")),
        endowment = pl.when(pl.col("endowment") == 0)
                    .then(1)
                    .otherwise(pl.col("endowment"))
    )

    return merged_df


def normalize_column(df: pl.DataFrame, column_name: str, method: str = "minmax") -> pl.DataFrame:
    """
    对列进行归一化处理

    Args:
        df: DataFrame
        column_name: 列名
        method: 归一化方法，"minmax" 或 "rank"
    """
    if method == "minmax":
        df_filled = df.with_columns(
            pl.col(column_name).fill_null(0)
        )
        min_val = df_filled[column_name].min()
        max_val = df_filled[column_name].max()
        if max_val - min_val > 0:
            return df_filled.with_columns(
                (pl.col(column_name) - min_val) / (max_val - min_val)
            )
        else:
            return df_filled.with_columns(
                pl.lit(0.0).alias(column_name)
            )
    elif method == "rank":
        df_filled = df.with_columns(
            pl.col(column_name).fill_null(0)
        )
        ranked = df_filled.select(
            pl.col(column_name).rank(method="dense", descending=True)
        ).to_series().to_numpy()
        max_rank = ranked.max()
        if max_rank > 0:
            normalized = 1 - (ranked - 1) / max_rank
            return df_filled.with_columns(
                pl.Series(normalized).alias(column_name)
            )
        else:
            return df_filled.with_columns(
                pl.lit(0.0).alias(column_name)
            )
    else:
        raise ValueError(f"Unknown normalization method: {method}")


def calculate_reputation_score(df: pl.DataFrame, weights: dict) -> pl.DataFrame:
    """计算声誉分数"""
    df = normalize_column(df, "university_influence", method="minmax")

    df = df.with_columns(
        influence_per_student = pl.col("university_influence") / pl.col("student_count").fill_null(1)
    )
    df = normalize_column(df, "influence_per_student", method="minmax")

    df = df.with_columns(
        reputation_score = (
            pl.col("university_influence").fill_null(0) * weights["sub_weights"]["university_influence"] +
            pl.col("influence_per_student").fill_null(0) * weights["sub_weights"]["influence_per_student"]
        )
    )

    return df


def calculate_academic_score(df: pl.DataFrame, weights: dict) -> pl.DataFrame:
    """计算学术能力分数"""
    for col in ["pagerank", "knowledge_complexity", "h_index", "Count", "Share"]:
        if col in df.columns:
            df = normalize_column(df, col, method="minmax")

    df = df.with_columns(
        academic_score_raw = (
            pl.col("pagerank").fill_null(0) * weights["sub_weights"]["pagerank"] +
            pl.col("knowledge_complexity").fill_null(0) * weights["sub_weights"]["knowledge_complexity"] +
            pl.col("h_index").fill_null(0) * weights["sub_weights"]["h_index"] +
            pl.col("Count").fill_null(0) * weights["sub_weights"]["nature_count"] +
            pl.col("Share").fill_null(0) * weights["sub_weights"]["nature_share"]
        )
    )

    df = df.with_columns(
        academic_per_student = pl.col("academic_score_raw") / pl.col("student_count").fill_null(1)
    )
    df = normalize_column(df, "academic_per_student", method="minmax")

    df = df.with_columns(
        academic_score = (
            pl.col("academic_score_raw").fill_null(0) * (1 - weights["sub_weights"]["academic_per_student"]) +
            pl.col("academic_per_student").fill_null(0) * weights["sub_weights"]["academic_per_student"]
        )
    )

    return df


def calculate_financial_score(df: pl.DataFrame, weights: dict) -> pl.DataFrame:
    """计算资金分数"""
    df = normalize_column(df, "endowment", method="minmax")

    df = df.with_columns(
        endowment_per_student = pl.col("endowment") / pl.col("student_count").fill_null(1)
    )
    df = normalize_column(df, "endowment_per_student", method="minmax")

    df = df.with_columns(
        financial_score = (
            pl.col("endowment").fill_null(0) * weights["sub_weights"]["endowment"] +
            pl.col("endowment_per_student").fill_null(0) * weights["sub_weights"]["endowment_per_student"]
        )
    )

    return df


def calculate_faculty_score(df: pl.DataFrame, weights: dict) -> pl.DataFrame:
    """计算师资力量分数"""
    df = normalize_column(df, "faculty_count", method="minmax")

    df = df.with_columns(
        faculty_per_student = pl.col("faculty_count") / pl.col("student_count").fill_null(1)
    )
    df = normalize_column(df, "faculty_per_student", method="minmax")

    df = df.with_columns(
        faculty_score = (
            pl.col("faculty_count").fill_null(0) * weights["sub_weights"]["faculty_count"] +
            pl.col("faculty_per_student").fill_null(0) * weights["sub_weights"]["faculty_per_student"]
        )
    )

    return df


def calculate_alumnus_score(df: pl.DataFrame, weights: dict) -> pl.DataFrame:
    """计算校友影响力分数"""
    for col in ["count_in_degree_ge10", "in_degree_total"]:
        if col in df.columns:
            df = normalize_column(df, col, method="minmax")

    df = df.with_columns(
        alumnus_score_raw = (
            pl.col("count_in_degree_ge10").fill_null(0) * weights["sub_weights"]["notable_alumni_count"] +
            pl.col("in_degree_total").fill_null(0) * weights["sub_weights"]["alumni_influence_total"]
        )
    )

    df = df.with_columns(
        alumnus_per_student = pl.col("alumnus_score_raw") / pl.col("student_count").fill_null(1)
    )
    df = normalize_column(df, "alumnus_per_student", method="minmax")

    df = df.with_columns(
        alumnus_score = (
            pl.col("alumnus_score_raw").fill_null(0) * (1 - weights["sub_weights"]["alumnus_per_student"]) +
            pl.col("alumnus_per_student").fill_null(0) * weights["sub_weights"]["alumnus_per_student"]
        )
    )

    return df


def calculate_final_score(df: pl.DataFrame, scoring_weights: dict) -> pl.DataFrame:
    """计算最终综合分数和排名"""

    df = df.with_columns(
        total_score = (
            pl.col("reputation_score").fill_null(0) * scoring_weights["reputation"]["weight"] +
            pl.col("academic_score").fill_null(0) * scoring_weights["academic"]["weight"] +
            pl.col("financial_score").fill_null(0) * scoring_weights["financial"]["weight"] +
            pl.col("faculty_score").fill_null(0) * scoring_weights["faculty"]["weight"] +
            pl.col("alumnus_score").fill_null(0) * scoring_weights["alumnus"]["weight"]
        )
    )

    score_columns = ["reputation_score", "academic_score", "financial_score", "faculty_score", "alumnus_score", "total_score"]
    for col in score_columns:
        df = df.with_columns(
            pl.when(pl.col(col).is_nan() | pl.col(col).is_infinite() | pl.col(col).is_null())
                .then(0.0)
                .otherwise(pl.col(col))
                .alias(col)
        )

    df = df.with_columns(
        rank = pl.col("total_score").rank(method="ordinal", descending=True).cast(pl.Int64)
    )

    final_df = df.select(
        "entity_id",
        "en_wiki_title",
        "reputation_score",
        "academic_score",
        "financial_score",
        "faculty_score",
        "alumnus_score",
        "total_score",
        "rank"
    )

    return final_df

def replay(dist: Path) -> pl.DataFrame:
    frame = merge_and_standardize_data(load_all_data(dist))
    for key, calculate in (
        ("reputation", calculate_reputation_score),
        ("academic", calculate_academic_score),
        ("financial", calculate_financial_score),
        ("faculty", calculate_faculty_score),
        ("alumnus", calculate_alumnus_score),
    ):
        frame = calculate(frame, SCORING_WEIGHTS[key])
    return calculate_final_score(frame, SCORING_WEIGHTS)


def verify(dist: Path) -> pl.DataFrame:
    actual = replay(dist)
    frozen = pl.read_parquet(dist / "university_final_scores_20251201.parquet")
    metrics = [name + "_score" for name in SCORING_WEIGHTS] + ["total_score"]
    keys = ["entity_id", *metrics, "rank"]
    actual, frozen = (frame.sort(keys) for frame in (actual, frozen))
    if actual.height != 16149 or not actual["entity_id"].equals(frozen["entity_id"]):
        raise ValueError("Changed scoring population or join multiplicity")
    for key in metrics:
        delta = (actual[key] - frozen[key]).abs()
        if delta.null_count() or not delta.is_finite().all() or delta.max() > 1e-9:
            raise ValueError(f"Score drift in {key}")
    if not actual.sort("rank")["total_score"].equals(frozen.sort("rank")["total_score"]):
        raise ValueError("Changed score order")
    if frozen["rank"].sort().to_list() != list(range(1, frozen.height + 1)):
        raise ValueError("Invalid frozen ordinal ranks")
    # The notebook assigned ordinal ranks after an unordered unique(). Keep its tie order.
    changed = (actual["rank"] != frozen["rank"]).sum()
    print(f"Verified {actual.height} score rows, retained {changed} frozen tie positions")
    return actual.with_columns(frozen["rank"]).sort("rank")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    verify(parser.parse_args().dist)
