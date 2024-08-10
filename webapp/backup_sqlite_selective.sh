DB=db.sqlite3

for t in $(sqlite3 $DB .tables | grep -v -e library_imagedata); do
    echo ".mode insert $t\nselect * from $t;"
done | sqlite3 $DB > backup.sql
