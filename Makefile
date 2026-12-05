.PHONY: test test-engine test-eval test-mcp test-console test-gateway eval

PY ?= python

test: test-engine test-eval test-mcp test-console test-gateway

test-engine:
	cd engine && $(PY) -m pytest

test-eval:
	$(PY) -m pytest eval/tests -q

test-mcp:
	cd mcp-github && npm ci && npm test

test-console:
	cd console && npm ci && npm run typecheck && npm test

test-gateway:
	cd gateway && mvn -B verify

eval:
	$(PY) eval/harness.py
