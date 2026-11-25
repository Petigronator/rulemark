# riskbro (working display name: Rulemark)

Real-time investing insights app. Plan: `ventures/risk-bro/product/2026-11-24-realtime-mvp-plan.md`.
Status: steps 1-2 of the build plan (skeleton, config, metrics).

## Setup
Python 3.13 venv in `.venv` (outside OneDrive). Dependencies: `requirements.txt`
(direct, pinned) and `requirements.lock.txt` (full freeze).
Copy `.env.example` to `.env` and fill in values. `.env` is git-ignored; never commit it.

## Run the tests
Run through the venv's Python directly, no activate needed:

    .venv\Scripts\python.exe -m pytest -v

Lint: `.venv\Scripts\python.exe -m ruff check .`
