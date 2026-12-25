
# NutriBudget NLP Pipeline V1

## Usage

from nlp_pipeline import nlp_pipeline

result = nlp_pipeline("Len thuc don voi 70k")

## Integration notes

- Interface Contract V1.0
- Database V4
- SVM Char V2 + Rule-based correction
- Entity Extraction with dictionary and regex
- Preserve the existing Dialogue Manager and Validator.
- Check needs_clarification before performing an action.
- Parsed status does not authorize an Engine call.
- Do not overwrite profile allergies/dislikes with empty lists.
- Unsupported dietary constraints require review.
- Preserve existing routes for auxiliary intents.
- Compare dependencies before modifying the app environment.
- Multi-turn conversation handling requires further testing.

Status: Integration candidate, not final production release.
