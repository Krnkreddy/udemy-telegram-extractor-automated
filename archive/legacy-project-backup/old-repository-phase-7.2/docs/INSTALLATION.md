# Installation Guide

## Prerequisites

- **Python 3.10+** (tested on 3.12)
- **Telegram API credentials** (api_id and api_hash)

## Step 1: Clone the Repository

```powershell
git clone https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram.git
cd Udemy-Coupon-Scraper-from-CourseFolder-Telegram
```

## Step 2: Install Dependencies

```powershell
py -3.12 -m pip install -r requirements.txt
```

## Step 3: Install Playwright (Optional)

Only needed for resolving indirect enrollment links:

```powershell
py -3.12 -m playwright install chromium
```

## Step 4: Get Telegram API Credentials

1. Visit [https://my.telegram.org/auth](https://my.telegram.org/auth).
2. Log in with your phone number.
3. Go to **API development tools**.
4. Create a new application (any name and platform).
5. Copy the **api_id** (integer) and **api_hash** (hex string).

## Step 5: Configure Credentials

```powershell
copy .env.example .env
```

Edit `.env` and fill in your credentials:

```env
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=your_telegram_api_hash_here
```

## Step 6: Verify Installation

```powershell
py -3.12 main.py --test
py -3.12 -m pytest tests/ -v
```

## Step 7: First Extraction

```powershell
py -3.12 main.py --full
```

On first run, Telethon will prompt for your phone number and a
verification code sent to your Telegram app.
