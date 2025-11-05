# Set UV_PREFIX based on NO_UV environment variable
UV_PREFIX := $(if $(NO_UV),,uv run --no-sync)

.PHONY: install
install:
	uv sync --no-dev

.PHONY: install-dev
install-dev:
	uv sync --all-groups

.PHONY: run
run:
	@echo "Starting ODBC MCP server..."
	$(UV_PREFIX) odbc-mcp

.PHONY: tidy
tidy:
	$(UV_PREFIX) ruff format .
	$(UV_PREFIX) ruff check --fix-only --show-fixes .

.PHONY: check
check:
	$(UV_PREFIX) ruff check .

.PHONY: sample-db
sample-db:
	@echo "Creating sample SQLite database..."
	$(UV_PREFIX) python create_sample_db.py
	@echo "Sample database created. Use the connection string shown above in your .env file."
