from flask import Flask
import socket

app = Flask(__name__)

@app.route("/")
def hello():
    hostname = socket.gethostname()
    return f"<h1>GitOps Cluster Lab</h1><p>Live Python reference workload.</p><p>Actual Docker container: {hostname}</p>"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)