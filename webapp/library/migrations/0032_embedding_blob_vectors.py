import numpy as np
from django.db import migrations, models


def json_to_blob(apps, schema_editor):
    """Re-store each JSON embedding as unit-length float32 bytes."""
    BookEmbedding = apps.get_model("library", "BookEmbedding")
    for embedding in BookEmbedding.objects.all().iterator(chunk_size=50):
        vector = np.asarray(embedding.embedding_vector, dtype=np.float32)
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector = vector / norm
        embedding.vector = vector.astype(np.float32).tobytes()
        embedding.save(update_fields=["vector"])


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0031_api_token"),
    ]

    operations = [
        migrations.AddField(
            model_name="bookembedding",
            name="vector",
            field=models.BinaryField(default=b""),
        ),
        migrations.AddField(
            model_name="bookembedding",
            name="input_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AlterField(
            model_name="bookrecommendation",
            name="recommendation_type",
            field=models.CharField(
                choices=[
                    ("semantic", "Semantic"),
                    ("author", "Author"),
                    ("genre", "Genre"),
                ],
                default="semantic",
                max_length=50,
            ),
        ),
        migrations.RunPython(json_to_blob),
        migrations.RemoveField(
            model_name="bookembedding",
            name="embedding_vector",
        ),
    ]
