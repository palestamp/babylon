from django.db import models


class Book(models.Model):
    isbn = models.CharField(max_length=20, null=True)
    title = models.CharField(max_length=500, null=True)
    author = models.CharField(max_length=200, null=True)
    publisher = models.CharField(max_length=200, null=True)
    publish_year = models.PositiveIntegerField(null=True)
    first_publish_year = models.PositiveIntegerField(null=True)
    language_code = models.CharField(max_length=2, null=True)
    number_of_pages = models.PositiveIntegerField(null=True)
    goodreads_id = models.CharField(max_length=32, null=True)
    cover_id = models.CharField(max_length=64, null=True)

    def __str__(self):
        return f"{self.title} by {self.author}"


class Price(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    distributor = models.CharField(max_length=200)
    book_price = models.PositiveIntegerField()
    shipping_cost = models.PositiveIntegerField()
    timestamp = models.DateTimeField()
