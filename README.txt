AI Meeting Assistant V3 · Exploring AI

Lokaal draaien
Installeer Python 3.11 of 3.12. Start op Windows met START.bat of voer uit:
    python -m pip install -r requirements.txt
    python app.py
Open http://127.0.0.1:5000. Whisper gebruikt het meertalige base-model op CPU.
Bij de eerste transcriptie is internet nodig om het model op te halen.
Een bestaande lokale meetings.db blijft bruikbaar en wordt genegeerd door Git.

Render
Gebruik het render.yaml-bestand met het Free-plan. De build haalt het
meertalige tiny-model op. De gehoste app accepteert maximaal 100 MB en twee
minuten audio per opname. Nieuwe vergaderingen gaan naar een aparte PostgreSQL-
database met het schema en het beleid uit supabase/migrations. Configureer DATABASE_URL voor
de rol meeting_app en stel het bijbehorende wachtwoord in via de databasebeheerder.
De app controleert het TLS-certificaat van de database met hostname-verificatie.

Zet een Fernet-sleutel als MEETING_ENCRYPTION_KEY in de geheime
omgevingsvariabelen van Render.
Bewaar de encryptiesleutel veilig. Dezelfde sleutel is nodig om bestaande online
vergaderingen te openen na een nieuwe deploy. FLASK_SECRET_KEY staat op automatisch
genereren bij een Blueprint. Bij directe installatie moet je ook deze instellen.

Gemini
Vul een API-sleutel van een geschikt Google AI Studio-project in op de pagina.
GEMINI_API_KEY kan optioneel als Render-geheim ingesteld worden. Gebruik alleen
een gratis AI Studio-project zonder actieve facturering als je kosten wilt
uitsluiten. Bij analyse gaat het transcript naar Google. Gebruik hiervoor
testtekst of vergaderingen die je met Google mag delen. Audio en sleutels worden
door de app niet opgeslagen. Downloadresultaten bevatten de transcriptie en analyse.

De openbare app vraagt geen toegangscode. Online vergaderingen horen bij de
browser waarin ze worden opgeslagen. Bij het wissen van cookies of op een ander
apparaat is die geschiedenis niet beschikbaar. De gedeelde Gemini-sleutel heeft
een daglimiet van 20 aanvragen. Een eigen sleutel blijft mogelijk.
