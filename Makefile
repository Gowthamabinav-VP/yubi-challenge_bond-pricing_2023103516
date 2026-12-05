.PHONY: run test clean

run:
	@python -m src.cli run --no-open-browser

test:
	python -m pytest

clean:
	rm -rf output/* sample_data/* .pytest_cache
	find . -type d -name "__pycache__" -exec rm -rf {} +
