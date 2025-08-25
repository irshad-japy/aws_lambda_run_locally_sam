sam build --use-container

sam local invoke tgepdfexpressstatementstaging --event events/sqs_statement_event.json --debug-port 5678

FOR /F "delims=" %i IN ('docker ps -a -n 1 -q') DO docker cp %i:/tmp/sample_numbered.pdf C:\Users\erirs\projects\finance-project\aws_lambdas\output\sample_numbered.pdf

FOR /F "delims=" %i IN ('docker ps -a -n 1 -q') DO docker cp %i:/tmp/line_items.csv C:\Users\erirs\projects\finance-project\aws_lambdas\output\line_items.csv
----------------------------------------
A) Copy from all SAM containers by name (safe):
FOR /F "delims=" %i IN ('docker ps -a --filter "name=samcli-local" -q') DO docker cp %i:/tmp C:\Users\erirs\projects\finance-project\aws_lambdas\output\tmp-%i

B) Copy from the most recently created container of the Lambda runtime image:
FOR /F "delims=" %i IN ('docker ps -a --filter "ancestor=public.ecr.aws/lambda/python:3.12-rapid-x86_64" -q') DO SET CID=%i & GOTO :gotcid :gotcid docker cp %CID%:/tmp C:\Users\erirs\projects\finance-project\aws_lambdas\output\tmp-%CID%

sam build --use-container
sam local invoke tgepdfexpressstatementstaging --event events/sqs_statement_event.json --debug-port 5678
sam local start-lambda

cd C:\Users\erirs\projects\finance-project\aws_lambdas
aws lambda invoke --function-name tgepdfexpressstatementstaging --payload fileb://events\sqs_statement_event.json --endpoint-url http://127.0.0.1:3001 out.json
