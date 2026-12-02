#!/usr/bin/env bash
# Regenerate placeholder Hindi voice notes with macOS's Lekha voice, as WhatsApp-style .opus.
# Not committed (TTS output); replace with real recordings for the demo.
set -euo pipefail
out=data/samples/voice; mkdir -p "$out"
say -v Lekha -o "$out/seller_return_consent.aiff" "भाई, जो माल पसंद नहीं आए, वो वापस भेज देना, कोई दिक्कत नहीं। बाकी का पेमेंट धारा के हिसाब से कर देना।"
say -v Lekha -o "$out/buyer_payment_claim.aiff" "मैंने चार मई को तीस हज़ार RTGS किया था, और चालीस थान बारह जून को वापस भेजे थे, बिल्टी नंबर अठ्ठासी हज़ार एक सौ तेईस।"
for f in "$out"/*.aiff; do ffmpeg -loglevel error -y -i "$f" -c:a libopus -b:a 24k "${f%.aiff}.opus" && rm "$f"; done
