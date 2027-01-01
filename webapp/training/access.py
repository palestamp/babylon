"""What a training account may do. Opening training at all is `training.open_training` (`webapp/access.py`); every
person's programs, workouts and sessions are their own. What is shared is the exercise catalogue, so changing it is
a permission of its own, and the "Training tenant" group (migration `0007_roles`) keeps to adding exercises:

- "Training tenant" opens training and adds exercises (on the page the catalogue links to, by naming a new one in a workout
  or session, or through the MCP tools); she never renames, re-muscles, archives, brings back or deletes one, which
  would change it for everyone.

A superuser (the owner) has every permission."""

ADD_EXERCISE = "training.add_exercise"
CHANGE_EXERCISE = "training.change_exercise"  # rename, kind, muscles, "fill in", archive and restore
DELETE_EXERCISE = "training.delete_exercise"

TENANT_GROUP = "Training tenant"
GROUPS = {TENANT_GROUP: ("open_training", "add_exercise")}
