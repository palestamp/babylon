from django.urls import path

from . import views

app_name = "dictionary"

urlpatterns = [
    path("", views.home, name="home"),
    path("saved/", views.saved, name="saved"),
    # a word is named by its lemma and part of speech, which an import never changes
    path("w/<str:lemma>/<str:pos>/", views.word, name="word"),
    path("w/<str:lemma>/<str:pos>/save/", views.save, name="save"),
    path("w/<str:lemma>/<str:pos>/translate/", views.translate, name="translate"),
]
