<div align="center">

<img src="./assets/banner.svg" width="100%" alt="FIGHTER EMPIRE — A living Telegram strategy ecosystem" />

# 👑 FIGHTER EMPIRE

**A living Telegram strategy ecosystem**

![Python](https://img.shields.io/badge/Python-Bot-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)
![Cloudflare](https://img.shields.io/badge/Cloudflare-Workers-F38020?style=for-the-badge&logo=cloudflare&logoColor=white)
![AI](https://img.shields.io/badge/AI-Advisor-6d5cff?style=for-the-badge)
![Persian](https://img.shields.io/badge/Persian-RTL-00b4d8?style=for-the-badge)

**[Features](#features)** · **[Architecture](#architecture)** · **[Quick Start](#quick-start)** · **[Roadmap](#roadmap)** · **[Ecosystem](#ecosystem)**

</div>

---

> بازی استراتژیک تلگرامی فارسی با ربات متنی و دکمه‌ای و مینی‌اپ گرافیکی همگام؛ شهر زنده، اقتصاد، ارتش، جنگ، اتحاد، بازار، فرمانده‌های تاریخی ایران و مشاور هوش مصنوعی — با رابط خلوت و اعداد دقیق.

<a id="features"></a>

## ✨ Features

| | |
|---|---|
| 🏙️ Living city | Housing, population, buildings and satisfaction |
| 💰 Exact economy | Jobs, properties, bank, loans, trade and taxes — unrounded numbers |
| ⚔️ Warfare | Ground, air, missiles, defense, shields and revenge |
| 👑 78 Iranian kings | Commanders from Achaemenid to Pahlavi eras |
| 🤖 AI advisor | Living commander, rival analysis and smart enemies |
| 📱 Synced Mini App | Graphical city and cinematic battles, synced with the bot |

<a id="architecture"></a>

## 🏗️ Architecture

```mermaid
flowchart LR
    P[Player] --> B[Telegram Bot]
    P --> M[Mini App]
    B <--> S[(Game State)]
    M <--> S
    B --> AI[AI Advisor]
    M --> CF[Cloudflare Workers]
```

<a id="quick-start"></a>

## 🚀 Quick Start

**Play now:** [@FighterEmpireBot](https://t.me/FighterEmpireBot) on Telegram.

Type `فایتر` in the bot to open the main menu, or tap **👉 الان چیکار کنم؟** for the next best step. No tokens or player data are stored in this repository.

<a id="roadmap"></a>

## 🗺️ Roadmap

- [ ] Seasonal world events and alliance wars
- [ ] Deeper living-city simulation in the Mini App
- [ ] Tournament seasons with transparent rewards
- [ ] More historical commanders and story missions

<a id="ecosystem"></a>

---

<div align="center">

### Part of one connected ecosystem

[PERSIAN NEXUS AI](https://github.com/reezaya2009k-ui/persian-nexus-ai) ·
[Fighter Empire](https://github.com/reezaya2009k-ui/fighter-empire) ·
[GLOBAL DOMINION](https://github.com/reezaya2009k-ui/global-dominion-rise-of-nations) ·
[CS & AI Platform](https://github.com/reezaya2009k-ui/cs-ai-learning-platform) ·
[AI BUSINESS OS](https://github.com/reezaya2009k-ui/ai-business-os) ·
[Neon Fighter](https://github.com/reezaya2009k-ui/neon-fighter) ·
[Counter: Desert Ops](https://github.com/reezaya2009k-ui/counter-desert-ops)

**Built by Mohammad Javad** · [Stay connected on Telegram: @Mmd_9946](https://t.me/Mmd_9946)

<sub>Real over decorative — working systems, clean interfaces, honest limits.</sub>

</div>

## Protocol constants

Game and Mini App sync metadata lives in `bot/constants.py`. The bot imports
`GAME_PROTOCOL_VERSION` and `MILITARY_UNLOCK_LEVEL` from that module, keeping
protocol compatibility separate from player balances and economy tuning.
