.PHONY: setup setup-mfa dev backend frontend test

setup:
	./scripts/setup.sh

setup-mfa:
	./scripts/setup_mfa.sh

dev:
	./scripts/start.sh

backend:
	cd backend && PYTHONPATH=. venv/bin/uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

test:
	cd backend && PYTHONPATH=. venv/bin/python -m pytest tests/ -v
