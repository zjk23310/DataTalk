"""Conservative validation of SQL against explicitly confirmed choices."""

import sqlglot
from sqlglot import exp

from .errors import DataError
from .policy import PolicyWarden


def check_confirmed_sql(sql: str, answers: dict) -> None:
    """Conservatively check supported choices; not a general correctness proof."""
    metric = answers.get("metric")
    status = answers.get("order_status")
    if not metric and not status:
        return
    # Reuse B's SQL allowlist before walking the AST. The execution entry point
    # validates it again; this is a semantic check, not the security boundary.
    checked = PolicyWarden.validate_sql(sql)
    tree = sqlglot.parse_one(checked, read="duckdb")
    if metric:
        sums = list(tree.find_all(exp.Sum))
        expected = "订单金额" if metric == "amount" else "销售数量"
        if len(sums) != 1 or not isinstance(sums[0].this, exp.Column) or sums[0].this.name != expected:
            raise DataError("NOT_ANALYZABLE", "生成的查询无法确认符合所选销量口径，请重新提问。")
    if status:
        status_columns = [col for col in tree.find_all(exp.Column) if col.name == "订单状态"]
        where = tree.args.get("where")
        if status == "all":
            valid = not status_columns
        else:
            # Require a top-level conjunct, with no nested query or disjunction.
            valid = False
            if where and not list(tree.find_all(exp.Subquery)) and not list(tree.find_all(exp.CTE)):
                clauses = []
                def flatten(node):
                    if isinstance(node, exp.Paren):
                        flatten(node.this)
                    elif isinstance(node, exp.And):
                        flatten(node.this)
                        flatten(node.expression)
                    else:
                        clauses.append(node)
                flatten(where.this)
                for clause in clauses:
                    if isinstance(clause, exp.EQ):
                        left, right = clause.this, clause.expression
                        for col, value in ((left, right), (right, left)):
                            if (isinstance(col, exp.Column) and col.name == "订单状态"
                                    and isinstance(value, exp.Literal) and value.is_string
                                    and value.this == "已完成" and len(status_columns) == 1):
                                valid = True
        if not valid:
            raise DataError("NOT_ANALYZABLE", "生成的查询无法确认符合所选订单范围，请重新提问。")
