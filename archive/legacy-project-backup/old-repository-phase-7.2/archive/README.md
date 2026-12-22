# archive/ — Previous Versions and Deprecated Scripts

This folder preserves historical code that has been replaced by the
unified modular architecture in `src/udemy_scraper/`.

**Nothing in this folder is actively used by the application.**

| Subfolder | Contents |
|-----------|----------|
| `deprecated/` | Scripts that were replaced by the unified extractor |
| `old_versions/` | Previous versions of the main extractor |
| `old_scripts/` | Experimental scripts from early development |

## Archived Scripts

### deprecated/
| Script | Original Purpose | Why Deprecated |
|--------|-----------------|----------------|
| `udemy_scraper.py` | Original simple Telegram scraper | No incremental scanning, no gap recovery |
| `Udemy_Scraper_2.py` | Simplified variant | No persistence, no error handling |

### old_versions/
| Script | Original Purpose | Why Archived |
|--------|-----------------|--------------|
| `udemy_extractor_v1.py` | Full-scan extractor (v1) | Replaced by modular architecture |
| `udemy_extractor_incremental_v1.py` | Incremental add-on (v1) | Had critical zero-visit bug |

### old_scripts/
Various experimental scripts from ChatGPT, DeepSeek, and Grok.
These were early attempts at building the scraper.

## Security Note

Hardcoded credentials have been removed from all archived scripts.
