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
    # univ data link to baidu baike

    继承以前的项目, 这里不进行启发式匹配, 直接使用数据库中已有的连接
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
    from src.unidata_pipeline.internal.tasks.links import get_baike_df

    baike_source_df = get_baike_df()
    baike_source_df = baike_source_df.rename({"country_alpha_2": "country_code"})
    baike_source_df
    return (baike_source_df,)


@app.cell
def _():
    from opencc import OpenCC

    oocc = OpenCC("t2s")
    return (oocc,)


@app.cell
def _(notebook_config, oocc, pl):

    university_joined_openalex_df = pl.read_parquet(
        notebook_config.OUTPUT_SETP_2_UNIVERSITY_LINK_OPENALEX_PARQUET
    )
    university_joined_openalex_df = university_joined_openalex_df.with_columns(
        zh_label=pl.col("zh_label").map_elements(oocc.convert),
        zh_wiki_title=pl.col("zh_wiki_title").map_elements(oocc.convert),
        zh_aliases=pl.col("zh_aliases").map_elements(lambda x: [oocc.convert(y) for y in x]),
    )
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

    return (
        CompareAliases,
        LinkingStrategy,
        RecordLinker,
        clean_university_title,
        pd,
        rl,
    )


@app.cell
def _(
    CompareAliases,
    LinkingStrategy,
    RecordLinker,
    baike_source_df,
    clean_university_title,
    pd,
    pl,
    rl,
    university_joined_openalex_df,
):
    # 对 baike 词条与 wikidata 词条建立连接

    class BaikeWikidataPrimaryStrategy(LinkingStrategy):
        """
        针对 Baike 和 Wikidata 的第一轮链接策略。
        使用原始标题进行比较。
        """

        def define_candidate_generator(self) -> rl.Index:
            indexer = rl.Index()
            indexer.block("country_code")
            return indexer

        def define_comparer(self) -> rl.Compare:
            compare = rl.Compare()
            # 比较英文标题
            compare.add(
                CompareAliases(
                    "en_titles",
                    "title_en",
                    method="jarowinkler",
                    label="title_en_similarity",
                )
            )
            # 比较英文别名和英文标题
            compare.add(
                CompareAliases(  # 假设 CompareAliases 是你自定义的类
                    "en_aliases",
                    "title_en",
                    method="jarowinkler",
                    label="alias_en_similarity",
                )
            )
            # 比较中文标题
            compare.add(CompareAliases("zh_titles", "title", label="title_zh_similarity"))
            # 比较中文别名和中文标题
            compare.add(
                CompareAliases(
                    "zh_aliases", "title", method="jarowinkler", label="alias_zh_similarity"
                )
            )
            # 精确匹配国家代码
            compare.exact("country_code", "country_code", label="country_match")
            return compare

        def define_composite_scores(self) -> dict:
            return {
                "zh_sim": lambda df: df[["title_zh_similarity", "alias_zh_similarity"]].max(
                    axis=1
                ),
                "en_sim": lambda df: df[["title_en_similarity", "alias_en_similarity"]].max(
                    axis=1
                ),
            }

        def get_extraction_passes(self) -> list:
            """定义第一轮链接的提取规则。"""
            return [
                {
                    "name": "Perfect Bilingual Match",
                    "filter": lambda df: (df["zh_sim"] >= 0.99) & (df["en_sim"] >= 0.99),
                    "confidence": 1.0,
                },
                {
                    "name": "Perfect Chinese Match",
                    "filter": lambda df: df["zh_sim"] >= 0.99,
                    "confidence": 0.99,
                },
                {
                    "name": "Perfect English Match",
                    "filter": lambda df: df["en_sim"] >= 0.99,
                    "confidence": 0.99,
                },
            ]


    # --- 定义第二轮链接的策略 (处理停用词) ---


    class BaikeWikidataSecondaryStrategy(BaikeWikidataPrimaryStrategy):
        """
        第二轮链接策略，继承自第一轮。
        主要区别在于它使用了不同的评分逻辑或阈值，
        并且它假设传入的DataFrame已经被预处理过了（例如去除了停用词）。
        这里我们仅调整评分阈值作为示例。
        """

        def get_extraction_passes(self) -> list:
            """定义第一轮链接的提取规则。"""
            return [
                {
                    "name": "Perfect Bilingual Match",
                    "filter": lambda df: (df["zh_sim"] >= 0.99) & (df["en_sim"] >= 0.99),
                    "confidence": 1.0,
                },
                {
                    "name": "Perfect Chinese Match",
                    "filter": lambda df: df["zh_sim"] >= 0.99,
                    "confidence": 0.99,
                },
                {
                    "name": "Perfect English Match",
                    "filter": lambda df: df["en_sim"] >= 0.99,
                    "confidence": 0.99,
                },
                {
                    "name": "High Confidence Bilingual",
                    "filter": lambda df: (df["zh_sim"] > 0.95) & (df["en_sim"] > 0.95),
                    "confidence": 0.95,
                },
            ]


    class GlobalStrategy(BaikeWikidataSecondaryStrategy):
        """
        """

        def define_candidate_generator(self) -> rl.Index:
            indexer = rl.Index()
            indexer.full()
            return indexer

    # --- 主执行函数 ---
    manual_redirect_list = [
        # {"qid": "Q190343", "lemma_id": "", "reason": "中央党校"},
        {"qid": "Q986430", "lemma_id": 3228510, "reason": "圣若瑟大学"},
        {"qid": "Q1075625", "lemma_id": 2027913, "reason": "宁波诺丁汉"},
        {"qid": "Q5613699", "lemma_id": 339309, "reason": "广西民族大学"},
        {"qid": "Q15934902", "lemma_id": 4777325, "reason": "香港中文大學（深圳）"},
        {"qid": "Q5654449", "lemma_id": 286392, "reason": "哈尔滨商业大学"},
        {"qid": "Q3274786", "lemma_id": 955556, "reason": "中国石油大学（北京）"},
        {"qid": "Q1322553", "lemma_id": 815433, "reason": "西藏大学"},
        {"qid": "Q8044666", "lemma_id": 62975982, "reason": "河南医药大学"},
        {"qid": "Q5072128", "lemma_id": 58462437, "reason": "苏州工学院"},
        # {"qid": "Q7060260", "lemma_id": 58462437, "reason": "苏州工学院"},
    ]


    # --- 主链接任务 ---
    def baike_link_tasks():
        """主链接流程"""
        df_manual_link_df = pl.DataFrame(manual_redirect_list)
        # 1. 加载初始数据
        df_target_full = baike_source_df.join(
            df_manual_link_df,on="lemma_id",how="anti"
        ).to_pandas().reset_index()

        df_wikidata_univ = university_joined_openalex_df.join(
            df_manual_link_df,left_on="entity_id", right_on="qid",how="anti"
        ).select(
            pl.concat_list(
                pl.col("en_wiki_title").replace("", None), pl.col("en_label").replace("", None),
            ).list.drop_nulls().list.unique().alias("en_titles"),
            pl.concat_list(
                pl.col("zh_wiki_title").replace("", None), pl.col("zh_label").replace("", None),
            ).list.drop_nulls().list.unique().alias("zh_titles"),
            "entity_id","country_code",pl.col("en_aliases"),pl.col("zh_aliases"),
        ).to_pandas().reset_index()

        # --- 第一轮链接 ---
        strategy_f1 = BaikeWikidataPrimaryStrategy()
        linker_f1 = RecordLinker(df_wikidata_univ, df_target_full, strategy_f1)
        df_final_links_f1 = linker_f1.run()

        print(f"第一轮链接完成，找到 {len(df_final_links_f1)} 个链接。")

        # --- 准备第二轮链接 ---
        # a. 找到未被链接的数据
        linked_source_ids = df_final_links_f1["source_entity_id"]
        linked_target_ids = df_final_links_f1["target_entity_id"]

        df_target_full_f2 = df_target_full[~df_target_full.index.isin(linked_target_ids)].copy()
        df_wikidata_univ_f2 = df_wikidata_univ[
            ~df_wikidata_univ.index.isin(linked_source_ids)
        ].copy()


        print(
            f"准备第二轮链接：找到 {len(df_wikidata_univ_f2)} 条未链接的Wikidata记录和 {len(df_target_full_f2)} 条未链接的Baike记录。"
        )

        df_target_full_f2.loc[:, "title_en"] = df_target_full_f2["title_en"].apply(
            lambda x: clean_university_title(x)
        )

        # 注意：对列表中的每个元素应用处理
        df_wikidata_univ_f2.loc[:, "en_titles"] = df_wikidata_univ_f2["en_titles"].apply(
            lambda lst: [clean_university_title(item) for item in lst]
        )
        df_wikidata_univ_f2.loc[:, "en_aliases"] = df_wikidata_univ_f2["en_aliases"].apply(
            lambda lst: [clean_university_title(item) for item in lst]
        )

        # --- 第二轮链接 ---
        if not df_wikidata_univ_f2.empty and not df_target_full_f2.empty:
            strategy_f2 = BaikeWikidataSecondaryStrategy()
            linker_f2 = RecordLinker(df_wikidata_univ_f2, df_target_full_f2, strategy_f2)
            df_final_links_f2 = linker_f2.run()
            print(f"第二轮链接完成，找到 {len(df_final_links_f2)} 个链接。")
        else:
            df_final_links_f2 = pd.DataFrame()

        # --- 第三轮链接 不再 country block---
        # a. 找到未被链接的数据
        linked_source_ids = df_final_links_f2["source_entity_id"]
        linked_target_ids = df_final_links_f2["target_entity_id"]

        df_target_full_f3 = df_target_full_f2[~df_target_full_f2.index.isin(linked_target_ids)].copy()
        df_wikidata_univ_f3 = df_wikidata_univ_f2[
            ~df_wikidata_univ_f2.index.isin(linked_source_ids)
        ].copy()

        if not df_target_full_f3.empty and not df_wikidata_univ_f3.empty:
            strategy_f3 = GlobalStrategy()
            linker_f3 = RecordLinker(df_wikidata_univ_f3, df_target_full_f3,  strategy_f3)
            df_final_links_f3 = linker_f3.run()
            print(f"第三轮链接完成，找到 {len(df_final_links_f3)} 个链接。")
        else:
            df_final_links_f3 = pd.DataFrame()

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
        df_merge_f2 = merge_and_format(df_final_links_f2, df_wikidata_univ, df_target_full,)
        df_merge_f3 = merge_and_format(df_final_links_f3, df_wikidata_univ, df_target_full,)

        df_merge_final = pd.concat([df_merge_f1, df_merge_f2, df_merge_f3], ignore_index=True)
        return pl.DataFrame(df_merge_final)

    baike_linked_df = baike_link_tasks()
    return baike_linked_df, manual_redirect_list


@app.cell
def _(baike_linked_df):
    baike_linked_df.select("entity_id", "lemma_id","title","title_en", "zh_titles","en_aliases","zh_aliases")
    return


@app.cell
def _(
    baike_linked_df,
    baike_source_df,
    manual_redirect_list,
    notebook_config,
    pl,
    university_joined_openalex_df,
):
    from schemas import BaikeLinkedSchema, validate_dataframe

    _df_1 = pl.DataFrame(manual_redirect_list).rename({"qid": "entity_id"}).join(
        baike_source_df, on="lemma_id", how="inner"
    ).join(
        university_joined_openalex_df,on="entity_id", how="inner"
    ).select("entity_id", "lemma_id","title")

    _df_2 = baike_linked_df.select("entity_id", "lemma_id","title")

    df_final = pl.concat([_df_1, _df_2])

    # Validate schema before writing
    is_valid, errors = validate_dataframe(df_final, "step_3_baike")
    if not is_valid:
        print(f"Schema validation warnings: {errors}")
    else:
        print("Schema validation passed!")

    df_final.write_parquet(
                notebook_config.OUTPUT_SETP_3_UNIVERSITY_LINK_BAIKE_PARQUET,
                compression="zstd",  # 压缩算法：zstd（推荐）、snappy、gzip 等
                compression_level=5, # 压缩级别（1-9，越高压缩率越高但速度越慢）
                use_pyarrow=True,    # 使用 pyarrow 引擎（兼容性更好）
        )
    print("Finished writing university_linked_openalex parquet file.")
    df_final
    return


@app.cell
def _(mo):
    mo.md(r"""
 
    """)
    return


if __name__ == "__main__":
    app.run()
