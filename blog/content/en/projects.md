+++
title = "Projects"
date = 2026-12-10
description = "Products & engineering systems built under Soly Girasol (solygirasol.ir), alongside open-source DevOps tools by Hosein Montazer."
tags = ["Projects", "Soly Girasol", "Knowly", "Tigel", "Screvia", "Navo", "Rithmo", "Open Source"]
author = "Hosein Montazer"
translationKey = "projects"
+++

Below are the active products and platforms built with [**Soly Girasol**](https://solygirasol.ir) — focused on practical, everyday tools across infrastructure engineering, bilingual voice AI, visual memory, and personal health — followed by open-source DevOps utilities.

| Product | Category | Platform & Status | Link |
| :--- | :--- | :--- | :--- |
| **Knowly** | Systems & Infrastructure Learning | Web Platform (`v2.0.0`) | [knowly.ir](https://knowly.ir) · [blog.knowly.ir](https://blog.knowly.ir) |
| **Tigel** | Bilingual Voice AI Companion | Android (`v1.0.10`) · Web | [tigen.ir](https://tigen.ir) · [solygirasol.ir/projects](https://solygirasol.ir/projects) |
| **Screvia** | Visual Memory & Screenshot Search | Android (`v1.4.1`) | [CafeBazaar](https://cafebazaar.ir/app/ir.screvia.app) · [solygirasol.ir/screvia](https://solygirasol.ir/screvia) |
| **Navo** | Voice Assistant & Action Orchestrator | Android (`v1.0.2`) | [CafeBazaar](https://cafebazaar.ir/app/com.navo.assistant) · [solygirasol.ir/navo](https://solygirasol.ir/navo) |
| **Rithmo** | Women's Health & Cycle Tracking | Android (`v1.0.10`) · Web | [rithmo.ir](https://rithmo.ir) · [CafeBazaar](https://cafebazaar.ir/app/ir.rithmo.app) |

---

## 🖥️ [Knowly](https://knowly.ir) — Systems & Infrastructure Learning

> *Master modern infrastructure from the ground up.*

An engineering knowledge base and interactive bilingual publication covering Linux kernel internals, packet-level networking, containers, distributed consensus, and AI infrastructure — paired with real SRE incident triage scenarios and audio podcasts.

- **Key Capabilities:** Deep Linux process/memory/PSI & `cgroups v2` models, TCP/IP & eBPF triage, architecture diagrams, and bilingual Persian/English guides.
- **Tech Stack:** `Next.js 16`, `React 19`, `TypeScript`, `Hugo`, `Mermaid.js`, `Vazirmatn`, `NexusLLM`.

---

## 🎙️ [Tigel](https://tigen.ir) — Bilingual Voice AI Companion (`v1.0.10`)

> *Speak naturally. Get real things done.*

A live bilingual Persian & English voice AI companion designed for natural, hands-free conversations (**LiveOrb**), direct Google Calendar scheduling, meeting transcription, camera vision, and 4 natural Persian studio voices (`Arman`, `Mehdi`, `Sahar`, `Razieh`).

- **Key Capabilities:** Real-time Voice Activity Detection with barge-in, Google Calendar & MCP tool execution, camera problem-solving & expense/meal logging, and private personal memory.
- **Tech Stack:** `React Native (Expo)`, `TypeScript`, `Python 3.12`, `FastAPI`, `WebSockets`, `Whisper STT`, `OmniVoice / Chatterbox TTS`.

---

## 🧠 [Screvia](https://solygirasol.ir/screvia) — Screenshot Memory & Search (`v1.4.1`)

> *Your camera roll is full of things meant for "later".*

Receipts, addresses, tracking numbers, and hundreds of screenshots — Screvia indexes text inside your images so you can search any keyword months later and find the exact screenshot immediately, with full on-device privacy.

- **Key Capabilities:** Multilingual Persian & English OCR, **Translate Image** directly from detail view, **Explore Image** similarity & library search, automatic categorization, and zero subscription limits.
- **Tech Stack:** `React Native`, `TypeScript`, `Django 5`, `Python 3.12`, `Celery`, `PostgreSQL Full-Text Search`, `Docker`.

---

## 🗣️ [Navo](https://solygirasol.ir/navo) — Voice Assistant & Actions (`v1.0.2`)

> *You don't always need to type.*

Tell Navo what's on your mind in natural, conversational Persian speech — from quick reminders to notes or tasks. Navo parses intent, Persian/Jalali dates (`فردا عصر`, `دوشنبه هفته بعد`), and prepares the structured action immediately.

- **Key Capabilities:** Conversational Persian speech recognition, natural Jalali date/time extraction, action-first workflow instead of raw transcription, and one-tap confirmation.
- **Tech Stack:** `React Native (Expo)`, `TypeScript`, `Python 3.14`, `Django 5`, `Celery`, `Whisper STT`, `PostgreSQL 15`, `Redis 7`.

---

## 🌸 [Rithmo](https://rithmo.ir) — Women's Health & Cycle Patterns (`v1.0.10`)

> *Your body tells a recurring story every month.*

A calm, private cycle, mood, and daily symptom tracker that learns your personal patterns from logged data rather than generic formulas — without ads, tracking, or clutter.

- **Key Capabilities:** Personal cycle regularity insights, sub-minute daily mood/energy/sleep logging, clean doctor summary exports, and calm AI reflections grounded in logged data.
- **Tech Stack:** `React Native`, `TypeScript`, `Django REST Framework`, `Python 3.12`, `PostgreSQL`, `Next.js`.

---

## 🛠️ Open-Source DevOps Utilities

- **[`ipam`](https://github.com/hoseinmontazer/ipam)** — Lightweight Go CLI & JSON-backed IP address management for Kubernetes, bare-metal, and Ansible/CI automation.
- **[`docker_registry_proxy`](https://github.com/hoseinmontazer/docker_registry_proxy)** — Transparent `/v2/` Docker Registry proxy with token auth and CORS support for restricted networks.
- **[`stickynotes`](https://github.com/hoseinmontazer/stickynotes)** — Zero-dependency single-binary Markdown sticky notes web app written in Go.

👉 Explore all products at [**solygirasol.ir/projects**](https://solygirasol.ir/projects) and open-source code on [**github.com/hoseinmontazer**](https://github.com/hoseinmontazer).
