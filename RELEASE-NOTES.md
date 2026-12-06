# Circe GM v10.1.0-dev.29

I wanted to ask Circe how the party was doing without sending a separate message for every detail. Now I can ask about water and rest in one turn, or get the time even if she can’t find a record of the fight I asked about. More of my quiet emotes made it to the narrator in testing. I also tightened the checks before she asks Foundry to change my equipment.

I used live Ollama to compare how she understood the same turns across builds. For the native Foundry buy, sell, and failed purchase, I supplied fixed plans after Ollama missed the trade intent. Foundry handled the transfers and receipts. When the stock ran out, no money moved. Circe skipped the after-purchase balance check and still told me the time.

Shopping through chat is still experimental. She sometimes misses which price I’m asking for, answers a past recovery question with current HP, needs a name to clear up a reference, or reads a quiet emote as a status request. The shop and inventory panels are still how I’d handle important trades.

Grab the Windows ZIP to try it. The standalone Control Panel, full-size roadmap and checksums are in the downloads too.

[Windows setup](INSTALL.txt) · [Combined-query test notes](docs/COMBINED-QUERIES.md) · [Changelog](CHANGELOG.md)
