import os, re, boto3, pymysql

s3 = boto3.client("s3")

DB_HOST = os.environ["DB_HOST"]
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]
TABLE   = os.environ.get("DB_TABLE", "dólar")

def handler(event, context):
    r = event["Records"][0]
    bucket = r["s3"]["bucket"]["name"]
    key = r["s3"]["object"]["key"]

    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()

    # timestamp desde el nombre del archivo
    m_ts = re.search(r"(\d{12,})", key)
    fechahora = int(m_ts.group(1)) if m_ts else None

    # primer número decimal en el contenido
    m_val = re.search(rb"\d+\.\d+", body)
    valor = float(m_val.group(0)) if m_val else None

    if not (fechahora and valor):
        return {"status": "skip"}

    conn = pymysql.connect(
        host=DB_HOST, port=DB_PORT, user=DB_USER,
        password=DB_PASS, database=DB_NAME, autocommit=True
    )
    with conn.cursor() as cur:
        cur.execute(f"CREATE TABLE IF NOT EXISTS `{TABLE}` (fechahora BIGINT, valor DOUBLE)")
        cur.execute(f"INSERT INTO `{TABLE}` (fechahora, valor) VALUES (%s, %s)", (fechahora, valor))
    conn.close()

    return {"status": "ok", "fechahora": fechahora, "valor": valor}
