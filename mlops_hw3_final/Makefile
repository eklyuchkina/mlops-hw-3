CONFIG ?= baseline
CONCURRENCY ?= 4
.PHONY: up health seed test eval load down clean dev
up:
	docker compose up -d --build --wait
health:
	docker compose exec -T agent python -m tools.run health
seed:
	docker compose exec -T agent python -m tools.run seed
test:
	docker compose exec -T agent python -m pytest -q
eval:
	docker compose exec -T agent python -m tools.run eval --config $(CONFIG)
dev:
	docker compose exec -T agent python -m tools.run eval --config $(CONFIG) --dataset dev --repeats 1
load:
	docker compose exec -T agent python -m tools.run load --config $(CONFIG) --concurrency $(CONCURRENCY)
down:
	docker compose down
clean:
	docker compose down -v
