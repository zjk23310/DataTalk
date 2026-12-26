"""Allow only the small analytical SQL subset used by the sales prototype."""

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError

from .errors import DataError

# Exact AST node names for the pinned sqlglot version. Unknown nodes fail closed.
_ALLOWED = frozenset("""
    Select From Table TableAlias Column Identifier Star Alias Distinct With CTE Subquery
    Where Group Having Order Ordered Limit Offset Filter
    Literal Null Boolean Paren Neg And Or Not EQ NEQ GT GTE LT LTE Is In Between Like ILike
    Add Sub Mul Div Mod Case If Nullif Coalesce
    Count Sum Avg Min Max Round Abs Ceil Floor
    Cast TryCast DataType DataTypeParam TimeToStr TimestampTrunc DateTrunc
    Extract Year Quarter Month Day Var
    AtTimeZone TimeToUnix DateDiff GenerateSeries Explode Window WindowSpec Greatest Least RegexpLike
""".split())
_UNITS = {"YEAR", "QUARTER", "MONTH", "WEEK", "DAY", "DOW", "ISODOW", "DOY", "HOUR"}
_TYPES = {"INT", "INTEGER", "BIGINT", "DOUBLE", "DECIMAL", "DATE", "TIMESTAMP",
          "TIMESTAMPNTZ", "VARCHAR", "TEXT", "BOOLEAN"}


def denied() -> DataError:
    return DataError("POLICY_DENIED", "仅支持对当前销售表的单条只读分析查询。", 403)


class PolicyWarden:
    @staticmethod
    def validate_sql(sql: str) -> str:
        """Return only the checked tree rendered in DuckDB syntax, never raw input."""
        if not isinstance(sql, str) or not sql.strip():
            raise DataError("INVALID_ARGUMENT", "查询内容不能为空。")
        if len(sql) > 8192 or "\x00" in sql:
            raise denied()
        try:
            statements = sqlglot.parse(sql, read="duckdb")
            if len(statements) != 1 or not isinstance(statements[0], exp.Select):
                raise denied()
            tree = statements[0]
            tables = {"sales"}
            for cte in tree.find_all(exp.CTE):
                if not isinstance(cte.this, exp.Select) or cte.alias.casefold() == "sales":
                    raise denied()
                tables.add(cte.alias.casefold())

            reads_sales = False
            for i, node in enumerate(tree.walk()):
                if i >= 512 or type(node).__name__ not in _ALLOWED:
                    raise denied()
                if isinstance(node, exp.Table):
                    if (not isinstance(node.this, exp.Identifier) or node.db or node.catalog
                            or node.name.casefold() not in tables):
                        raise denied()
                    reads_sales |= node.name.casefold() == "sales"
                if isinstance(node, exp.With) and node.args.get("recursive"):
                    raise denied()
                if isinstance(node, exp.Var) and node.name.upper() not in _UNITS:
                    raise denied()
                if isinstance(node, exp.DataType) and node.this.name not in _TYPES:
                    raise denied()
            if not reads_sales:
                raise denied()
            return tree.sql(dialect="duckdb", identify=True, comments=False,
                            unsupported_level=ErrorLevel.RAISE)
        except (SqlglotError, RecursionError, ValueError, TypeError, AttributeError, IndexError):
            raise denied() from None
