\getenv database POSTGRES_DB
\getenv token LINEUP_TEST_DB_TOKEN
\set marker 'lineup-test:' :token
COMMENT ON DATABASE :"database" IS :'marker';
