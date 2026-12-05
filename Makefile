.PHONY: install backend frontend

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

frontend:
	cd frontend && npm run dev

# FR-007 跨年重名情景端到端验收（自带临时库与线程内后端，65 项断言）
verify-fr007:
	cd backend && .venv/bin/python scripts/verify_fr007_scenario.py
