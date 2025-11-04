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

.PHONY: test
test:
	@echo "Running tests..."
	$(UV_PREFIX) pytest tests/ --cov=src --cov-report=term-missing --cov-report=html --cov-report=xml
	@echo "Tests completed."

.PHONY: sample-db
sample-db:
	@echo "Creating sample SQLite database..."
	$(UV_PREFIX) python create_sample_db.py
	@echo "Sample database created. Use the connection string shown above in your .env file."

.PHONY: clean
clean:
	@echo "Cleaning up build artifacts..."
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
	rm -rf .pytest_cache/
	rm -rf htmlcov/
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	@echo "Clean completed."