#!/bin/bash
set -e

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    echo "Waiting for primary to be ready..."
    until pg_isready -h pg-primary -p 5432 -U app; do
        sleep 1
    done

    echo "Running pg_basebackup..."
    rm -rf "$PGDATA"/*
    PGPASSWORD=repl_pass pg_basebackup \
        -h pg-primary \
        -p 5432 \
        -U replicator \
        -D "$PGDATA" \
        -Fp -Xs -P -R

    chown -R postgres:postgres "$PGDATA"
    chmod 0700 "$PGDATA"
fi

exec docker-entrypoint.sh postgres -c hot_standby=on
