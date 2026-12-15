"""Machine learning components: sentiment, course retrieval, review themes, hybrid ranking.

Training/evaluation jobs read a *versioned processed layer* (data/processed/<run_id>) so every
model is traceable to the exact data it was trained on. Inference code (ranking, retrieval
query) is separate from training code and is what the backend imports.
"""
