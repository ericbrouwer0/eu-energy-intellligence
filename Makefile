.PHONY: setup demo test evaluate lint
setup:
	uv sync --frozen
demo:
	uv run gridlens serve
test:
	uv run pytest -q
lint:
	uv run ruff check .
	uv run ruff format --check .
evaluate:
	uv run python evaluations/run.py
