def evaluate(expr: str) -> float:
    """Evaluates an arithmetic expression and returns a float.

    Numbers: integers and decimals ("3", "2.5", ".5"). Operators: + - * / and ** (power), with the usual
    precedence: ** binds tightest and is right-associative (2**3**2 == 512); then unary minus and plus
    (-2**2 == -4); then * and / (left-associative); then + and - (left-associative). Parentheses group.
    Whitespace is ignored. Raises ValueError for anything malformed (empty input, unbalanced parentheses,
    a dangling operator, two numbers in a row, unknown characters) and ZeroDivisionError for division by zero.
    """
    raise NotImplementedError
