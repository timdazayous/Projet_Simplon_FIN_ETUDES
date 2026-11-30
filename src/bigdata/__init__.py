"""Spark side of the big-data source (Issues #62 and #63).

Kept apart from ``src.data`` on purpose: the code in this package runs inside the Spark
container (Python 3.10, no project dependency installed), so it imports nothing but the
standard library and pyspark.
"""
