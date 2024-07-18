from django.db import models


# Create your models here.
class Book(models.Model):
    isbn = models.PositiveBigIntegerField()
    title = models.CharField(max_length=500)
    author = models.CharField(max_length=200)
    publisher = models.CharField(max_length=200)

    def __str__(self):
        return f"{self.title} by {self.author}"


class PriceRange(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    min_amount = models.PositiveIntegerField()
    max_amount = models.PositiveIntegerField()
    date = models.DateField()
