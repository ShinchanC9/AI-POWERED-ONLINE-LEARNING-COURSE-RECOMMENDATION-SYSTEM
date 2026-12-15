"""Big Data layer: HDFS/Hive/Spark jobs, their dataset contracts and parity checks.

Spark jobs live in ``bigdata.jobs`` and run inside WSL (PySpark from the Spark install).
Everything else here is plain Python and runs on Windows as well.
"""
