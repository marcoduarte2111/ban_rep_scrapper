import os
import time
import urllib.request
import boto3

# URL del Banco de la República
URL = "https://totoro.banrep.gov.co/estadisticas-economicas/rest/consultaDatosService/consultaMercadoCambiario"

# Cliente de S3
s3 = boto3.client("s3")

# Bucket destino, definido en zappa_settings.json
BUCKET = os.environ.get("TARGET_BUCKET", "dolar_raw_e3o2dmi2m")


def fetch_and_store(event=None, context=None):
    """
    Función que será ejecutada por Zappa como Lambda programada.
    Descarga los datos del dólar del BanRep y los guarda en S3.
    """

    try:
        # 1. Descargar la respuesta tal cual
        with urllib.request.urlopen(URL) as response:
            raw_data = response.read()

        # 2. Crear un nombre de archivo con timestamp en ms
        timestamp = str(int(time.time() * 1000))
        key = f"dolar-{timestamp}.json"

        # 3. Guardar en el bucket
        s3.put_object(
            Bucket=BUCKET,
            Key=key,
            Body=raw_data,
            ContentType="application/json"
        )

        print(f"Archivo guardado en s3://{BUCKET}/{key}")
        return {"status": "ok", "file": f"s3://{BUCKET}/{key}"}

    except Exception as e:
        print(f"Error: {e}")
        return {"status": "error", "message": str(e)}


# Para pruebas locales: ejecutar `python app.py`
if __name__ == "__main__":
    print(fetch_and_store())



