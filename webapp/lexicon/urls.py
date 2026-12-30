from django.urls import path

from . import views

app_name = "lexicon"

# A word is named by its lemma and part of speech, which an import never changes. A lemma may hold a slash
# (`9/11-aanslag`), hence `path:`, and the word's actions come before the word itself so it doesn't swallow them.
WORD = "<slug:dictionary>/w/<path:lemma>/<str:pos>/"

urlpatterns = [
    path("", views.index, name="index"),
    path("<slug:dictionary>/", views.home, name="home"),
    path("<slug:dictionary>/saved/", views.saved, name="saved"),
    path("<slug:dictionary>/review/", views.review_page, name="review"),
    path("<slug:dictionary>/stats/", views.stats_page, name="stats"),
    path("<slug:dictionary>/review/<int:pk>/", views.review_answer, name="answer"),
    path(f"{WORD}save/", views.save, name="save"),
    path(f"{WORD}forget/", views.forget, name="forget"),
    path(f"{WORD}sense/", views.sense, name="sense"),
    path(f"{WORD}pause/", views.pause, name="pause"),
    path(f"{WORD}note/", views.note, name="note"),
    path(f"{WORD}translate/", views.translate, name="translate"),
    path(WORD, views.word, name="word"),
]
