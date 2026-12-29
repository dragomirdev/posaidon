"""Checks the loader against a real local Delta table, with 9 agents writing at once.
Needs Java, pyspark and delta-spark. Run: python tests/check_delta.py"""
import sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

from intelligence_desk.agents import AGENTS
from intelligence_desk.bronze import DeltaSink
from intelligence_desk.core import Agent, Record

tmp = tempfile.mkdtemp()
spark = configure_spark_with_delta_pip(
    SparkSession.builder.master("local[4]")
    .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
    .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
    .config("spark.sql.shuffle.partitions", "2").config("spark.sql.warehouse.dir", tmp)
    .config("spark.driver.extraJavaOptions", f"-Dderby.system.home={tmp}")).getOrCreate()
spark.sparkContext.setLogLevel("ERROR")
at = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def fake(agent_name, value):
    class A(Agent):
        name = agent_name
        def sources(self):
            return {"x": lambda: [Record("s", "id", str(i), {"v": value}, value=value, observed_at=at) for i in range(20)]}
    return A(http=object()).run()


sink = DeltaSink(spark, "bronze")


def everyone(value):
    with ThreadPoolExecutor(9) as pool:
        return list(pool.map(lambda n: sink.write(fake(n, value)), AGENTS))


assert everyone(1.0) == [20] * 9, "first load"
assert everyone(1.0) == [0] * 9, "re-run must add nothing"
assert everyone(2.0) == [20] * 9, "revised figures must be kept as new rows"
t = spark.table("bronze.intelligence_raw")
assert t.count() == 360 and t.select("agent").distinct().count() == 9
assert t.where("observed_at = timestamp'2026-12-01 12:00:00 UTC'").count() == 360
assert spark.table("bronze.intelligence_runs").count() == 27
print("Delta check passed: 360 rows, 27 runs")
