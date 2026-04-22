BACKEND_DIR  := backend
FRONTEND_DIR := frontend
TEMP_DIR     := temp
FRONTEND_PID := $(TEMP_DIR)/frontend.pid
FRONTEND_LOG := $(TEMP_DIR)/frontend.log

DC := docker compose

.PHONY: setup start stop restart \
        setup-backend setup-frontend \
        start-backend start-frontend \
        stop-backend  stop-frontend \
        restart-backend restart-frontend

# ---------- aggregate targets ----------
setup:   setup-backend setup-frontend start
start:   start-backend start-frontend
stop:    stop-frontend stop-backend
restart: restart-backend restart-frontend

# ---------- backend (Django + Postgres + Redis + Celery via docker compose) ----------
setup-backend:
	cd $(BACKEND_DIR) && $(DC) build

start-backend:
	cd $(BACKEND_DIR) && $(DC) up -d

stop-backend:
	cd $(BACKEND_DIR) && $(DC) down

restart-backend:
	cd $(BACKEND_DIR) && $(DC) restart

# ---------- frontend (Next.js dev server, backgrounded with PID file) ----------
setup-frontend:
	cd $(FRONTEND_DIR) && npm install

start-frontend: | $(TEMP_DIR)
	@if [ -f $(FRONTEND_PID) ] && kill -0 $$(cat $(FRONTEND_PID)) 2>/dev/null; then \
		echo "Frontend already running (pid=$$(cat $(FRONTEND_PID)))"; \
	else \
		echo "Starting frontend on http://localhost:3000 (logs: $(FRONTEND_LOG))"; \
		cd $(FRONTEND_DIR) && nohup npm run dev > ../$(FRONTEND_LOG) 2>&1 & echo $$! > $(FRONTEND_PID); \
	fi

stop-frontend:
	@if [ -f $(FRONTEND_PID) ]; then \
		pid=$$(cat $(FRONTEND_PID)); \
		echo "Stopping frontend (pid=$$pid)"; \
		pkill -P $$pid 2>/dev/null || true; \
		kill $$pid 2>/dev/null || true; \
		rm -f $(FRONTEND_PID); \
	fi
	@fuser -k 3000/tcp 2>/dev/null || true

restart-frontend: stop-frontend start-frontend

$(TEMP_DIR):
	@mkdir -p $(TEMP_DIR)
