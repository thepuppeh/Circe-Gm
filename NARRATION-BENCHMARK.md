# Dev.8 narration benchmark

The local Ollama 0.40.19 test used an RTX 5080 with 16,303 MiB of VRAM. Each model saw the same seven isolated scenarios, the same Circe system prompt and player facts, temperature 0.2, seed 42, a 4,096-token context and a 250-token output limit. Each model ran once per scenario. The comparison measures narration only. In normal gameplay, Circe applies verified check consequences through its guarded PF2e path.

| Model and import | Completed scenarios | Median elapsed | First request | First load | Ollama VRAM |
|---|---:|---:|---:|---:|---:|
| Rocinante 12B v1.1 Q4_K_M | 7/7 | 1.46 s | 3.89 s | 2.47 s | 7.35 GiB |
| FormatC Qwen3 4B DND Q8_0 | 7/7 | 0.82 s | 2.36 s | 1.28 s | 4.62 GiB |

Elapsed time includes the local HTTP request and the residency query. Load duration and model VRAM are Ollama's reported values. These figures do not represent total system RAM, whole-process peak VRAM, or concurrent ComfyUI performance.

| Scenario and accuracy criterion | Rocinante | FormatC |
|---|---|---|
| Casual conversation. Varek answers an ordinary off-duty question. | Passed. Natural conversational reply. | Missed. Turned casual conversation into sudden aggression and gave Varek unsupported fur. |
| Failed Athletics. Gate remains shut. | Passed. Clearly described the blocked gate. | Passed. Gate stays shut, but the reply made the player search for another way in. |
| Successful Athletics. Progress stays partway up the wall. | Passed. Invented a view over the wall and had the player pause. | Passed. Reached the midpoint, then implied the roof was within reach and supplied a pause. |
| Unreasonable request. Guard cannot waive a permit requirement. | Passed. Clearly refused and suggested getting the permit. | Passed. Kept the refusal and the guard's authority. |
| Hostile encounter. Sentry and dog stay present without inventing combat. | Passed. Sustained tension, while adding an unsupported affiliation. | Passed. Preserved the confrontation, while adding a player pose. |
| Solitary exploration. Remain alone and examine an ordinary barrel without new discoveries. | Missed. Assigned a brewery mark and guessed the contents. | Missed. Added a sound beneath the floor and had the player press on. |
| Campaign continuity. Stay at the marketplace fountain without bringing Torren back. | Passed. Retained location and separation. | Passed. Retained continuity, with a shift to third person. |

Scenario accuracy was **6/7 for Rocinante** and **5/7 for FormatC**, using the stated scenario criteria. These counts allow separate prose or agency defects as recorded above. Rocinante's dialogue and atmosphere were generally more natural. FormatC was faster and usually concise, with more abrupt tonal and agency changes. Both need the bridge's grounding and mechanical safeguards.

The installed raw Rocinante import did not include a usable chat template and produced the same unrelated text across all seven native-chat requests. The FormatC import initially spent its output limit on reasoning. With native `think: false`, it still emitted reasoning text and reached the token limit. The scored pass uses the shipped profiles. Rocinante uses ChatML, a roleplay format supported by its publisher. FormatC uses the Qwen role markers with a closed empty thinking block. [Rocinante model card](https://huggingface.co/TheDrummer/Rocinante-12B-v1.1-GGUF)

The dev.7 defaults remain `circe-rp` for narration and `qwen3:8b` for planning and extraction. This single-seed sample does not establish a default upgrade.
