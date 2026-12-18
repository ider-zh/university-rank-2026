import marimo

__generated_with = "0.20.2"
app = marimo.App()


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    mo.md(r"""
    # gaokao cn data static

    1. 从中提取本科生数, 使用前计划制度年的招生数
    2. 提取坐标
    """)
    return


@app.cell
def _():
    from helper import PROJECT_ROOT
    from src.unidata_pipeline.config import notebook_config

    return (notebook_config,)


@app.cell
def _():
    import polars as pl
    import pathlib
    from wikikit import WikiKit
    from typing import Optional
    import json
    import re

    return (pl,)


@app.cell
def _():
    from src.unidata_pipeline.internal.services.gaokao_cn_service import (
        GaoKaoCnService,
    )
    from src.unidata_pipeline.config import settings

    def get_gaokao_data_list():
        gaokao_sever = GaoKaoCnService(settings.GLOBAL_VERSION)
        dict_list = gaokao_sever.get_school_all()

        return dict_list

    gaokao_data_list = get_gaokao_data_list()
    len(gaokao_data_list)
    return (gaokao_data_list,)


@app.cell
def _(gaokao_data_list, pl):
    # 抽取 招生数和学校坐标
    from src.unidata_pipeline.internal.models.sources.gaokao_cn import GaoKaoCnEntity

    def _get_coordian(school_entity: GaoKaoCnEntity) -> tuple:
        lat, lng = None, None
        if school_entity.school_poi:
            for item in school_entity.school_poi["fenxiao_list"]:
                lat = item.get("lat", None)
                lng = item.get("lng", None)
                if lat:
                    break
        if lat and lng:
            return {
                "latitude": float(lat),
                "longitude": float(lng),
            }
        return None

    def _get_enroll_count(school_entity: GaoKaoCnEntity) -> int:
        current_year = 2025
        total_undergraduate = 0
        if school_entity.school_special_plan:
            for item in school_entity.school_special_plan:

                special_plan_year = 4
                if "四" in item["length"]:
                    special_plan_year = 4
                elif "五" in item["length"]:
                    special_plan_year = 5

                if item["year"] > current_year - special_plan_year:
                    total_undergraduate += item["num"]

        return total_undergraduate

    _ret_list = []
    for item in gaokao_data_list:
        coordian = _get_coordian(item)
        enroll_count = _get_enroll_count(item)
        _ret_list.append(
            {
                "school_id": item.school_id,
                "enroll_count": enroll_count,
                "coordinate": coordian,
            }
        )
    gaokao_cn_stats_df = pl.DataFrame(_ret_list)
    gaokao_cn_stats_df
    return (gaokao_cn_stats_df,)


@app.cell
def _(notebook_config, pl):

    gaokao_cn_link_df = pl.read_parquet(
        notebook_config.OUTPUT_SETP_4_UNIVERSITY_LINK_GAOKAO_CN_PARQUET
    )
    gaokao_cn_link_df
    return (gaokao_cn_link_df,)


@app.cell
def _(gaokao_cn_link_df, gaokao_cn_stats_df, notebook_config):
    final_stats_df =gaokao_cn_link_df.join(
        gaokao_cn_stats_df,
        on="school_id",
        how="left",
    )

    final_stats_df.write_parquet(
            notebook_config.OUTPUT_SETP_5_GAOKAO_CN_STATS_PARQUET,
            compression="zstd",  # 压缩算法：zstd（推荐）、snappy、gzip 等
            compression_level=5, # 压缩级别（1-9，越高压缩率越高但速度越慢）
            use_pyarrow=True,    # 使用 pyarrow 引擎（兼容性更好）
    )

    final_stats_df
    return


@app.cell
def _(baike_df, notebook_config, pl):
    from opencc import OpenCC

    oocc = OpenCC("t2s")

    university_joined_openalex_df = pl.read_parquet(
        notebook_config.OUTPUT_SETP_2_UNIVERSITY_LINK_OPENALEX_PARQUET
    )
    university_joined_openalex_df = university_joined_openalex_df.with_columns(
        zh_label=pl.col("zh_label").map_elements(oocc.convert),
        zh_wiki_title=pl.col("zh_wiki_title").map_elements(oocc.convert),
        zh_aliases=pl.col("zh_aliases").map_elements(lambda x: [oocc.convert(y) for y in x]),
    ).join(baike_df, on="entity_id", how="left").with_columns(
        pl.concat_list(
            pl.col("zh_label").replace("", None), pl.col("zh_wiki_title").replace("", None), pl.col("title").replace("", None),
        ).list.drop_nulls().list.unique().alias("zh_titles"),
    ).select("entity_id","zh_titles","zh_aliases","country_code").filter(pl.col("country_code") == "CN")
    university_joined_openalex_df
    return (university_joined_openalex_df,)


@app.cell
def _():
    from link_helper import (
        LinkingStrategy,
        RecordLinker,
        CompareAliases,
        clean_university_title
    )
    import pandas as pd
    import recordlinkage as rl

    return CompareAliases, LinkingStrategy, RecordLinker, pd, rl


@app.cell
def _(
    CompareAliases,
    LinkingStrategy,
    RecordLinker,
    gaokao_df,
    pd,
    pl,
    rl,
    university_joined_openalex_df,
):
    # 对 Gaokao 词条与 wikidata 词条建立连接

    class GaokaoWikidataPrimaryStrategy(LinkingStrategy):
        """
        针对 Gaokao 和 Wikidata 的第一轮链接策略。
        gaokao cn 限制中国大学
        """

        def define_candidate_generator(self) -> rl.Index:
            indexer = rl.Index()
            indexer.full()
            return indexer

        def define_comparer(self) -> rl.Compare:
            compare = rl.Compare()

            # 比较中文标题
            compare.add(CompareAliases("zh_titles", "title", label="title_zh_similarity"))
            # 比较中文别名和中文标题
            compare.add(
                CompareAliases(
                    "zh_aliases", "title", method="jarowinkler", label="alias_zh_similarity"
                )
            )
            return compare

        def define_composite_scores(self) -> dict:
            return {
                "zh_sim": lambda df: df[["title_zh_similarity", "alias_zh_similarity"]].max(
                    axis=1
                ),
            }

        def get_extraction_passes(self) -> list:
            """定义第一轮链接的提取规则。"""
            return [
                {
                    "name": "Perfect Bilingual Match",
                    "filter": lambda df: (df["zh_sim"] >= 0.99) ,
                    "confidence": 1.0,
                },
                {
                    "name": "Perfect Chinese Match",
                    "filter": lambda df: df["zh_sim"] >= 0.99,
                    "confidence": 0.99,
                },
                {
                    "name": "Maybe Chinese Match",
                    "filter": lambda df: (df["zh_sim"] > 0.95),
                    "confidence": 0.95,
                },
            ]


    # --- 主链接任务 ---
    def gaokao_link_tasks():
        """主链接流程"""
        # 1. 加载初始数据
        df_target_full = gaokao_df.to_pandas().reset_index()

        df_wikidata_univ = university_joined_openalex_df.to_pandas().reset_index()

        # --- 第一轮链接 ---
        strategy_f1 = GaokaoWikidataPrimaryStrategy()
        linker_f1 = RecordLinker(df_wikidata_univ, df_target_full, strategy_f1)
        df_final_links_f1 = linker_f1.run()

        print(f"第一轮链接完成，找到 {len(df_final_links_f1)} 个链接。")


        # --- 合并和保存结果 ---
        def merge_and_format(links_df, source_df, target_df):
            if links_df.empty:
                return pd.DataFrame()
            return links_df.merge(
                target_df, left_on="target_entity_id", right_on="index", how="left"
            ).merge(
                source_df, left_on="source_entity_id", right_on="index", how="left"
            )


        df_merge_f1 = merge_and_format(df_final_links_f1, df_wikidata_univ, df_target_full,)

        df_merge_final = pd.concat([df_merge_f1, ], ignore_index=True)
        return pl.DataFrame(df_merge_final)

    gaokao_linked_df = gaokao_link_tasks()
    gaokao_linked_df
    return (gaokao_linked_df,)


@app.cell
def _(gaokao_linked_df, notebook_config):
    from schemas import validate_dataframe

    df_final = gaokao_linked_df.select("entity_id","school_id","title")

    # Validate schema before writing
    is_valid, errors = validate_dataframe(df_final, "step_4_gaokao_cn")
    if not is_valid:
        print(f"Schema validation warnings: {errors}")
    else:
        print("Schema validation passed!")

    df_final.write_parquet(
                notebook_config.OUTPUT_SETP_4_UNIVERSITY_LINK_GAOKAO_CN_PARQUET,
                compression="zstd",  # 压缩算法：zstd（推荐）、snappy、gzip 等
                compression_level=5, # 压缩级别（1-9，越高压缩率越高但速度越慢）
                use_pyarrow=True,    # 使用 pyarrow 引擎（兼容性更好）
        )
    print("Finished writing df_final parquet file.")
    df_final
    return


@app.cell
def _(mo):
    mo.md(r"""
 
    """)
    return


if __name__ == "__main__":
    app.run()
