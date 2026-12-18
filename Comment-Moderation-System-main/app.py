from flask import Flask, render_template, request, jsonify
from db_example import get_connection
import joblib
import torch
import numpy as np
import re
import contractions
from transformers import AutoTokenizer, AutoModel, AutoModelForSequenceClassification

app = Flask(__name__)


# LOAD MODELS

svm_model = joblib.load("saved_model/svm_bert_model.pkl")
scaler = joblib.load("saved_model/scaler.pkl")

tokenizer = AutoTokenizer.from_pretrained("saved_model/hatebert")

# BERT for embeddings
bert_embed_model = AutoModel.from_pretrained("saved_model/hatebert")
bert_embed_model.eval()

# BERT classifier
bert_cls_model = AutoModelForSequenceClassification.from_pretrained("saved_model/hatebert")
bert_cls_model.eval()

print("Models loaded successfully")


def preprocess_text(text):
    if not isinstance(text, str):
        return ""
    text = text.strip().lower()
    text = re.sub(r"http\S+|www\.\S+", "<url>", text)
    text = re.sub(r"@\w+", "<user>", text)
    text = contractions.fix(text)
    text = re.sub(r"\s+", " ", text)
    text = text.encode("ascii", errors="ignore").decode()
    return text.strip()


def get_embedding(text):
    inputs = tokenizer(
        text,
        return_tensors="pt",
        truncation=True,
        padding=True,
        max_length=128
    )

    with torch.no_grad():
        outputs = bert_embed_model(**inputs)

    return outputs.last_hidden_state[:, 0, :].numpy()[0]


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/predict", methods=["POST"])
def predict():
    con = None
    cur = None

    try:
        data = request.get_json()
        text = data.get("comment", "")

        if not text:
            return jsonify({"error": "Empty input"}), 400

        clean = preprocess_text(text)

        
        # SVM PIPELINE
        
        embedding = get_embedding(clean)
        scaled = scaler.transform([embedding])

        # decision score
        svm_score = svm_model.decision_function(scaled)[0]

        # convert to probability using sigmoid
        svm_conf = 1 / (1 + np.exp(-svm_score))

        svm_pred = 1 if svm_score > 0 else 0

        
        # BERT CLASSIFIER
        
        inputs = tokenizer(
            clean,
            return_tensors="pt",
            truncation=True,
            padding=True,
            max_length=128
        )

        with torch.no_grad():
            outputs = bert_cls_model(**inputs)

        probs = torch.softmax(outputs.logits, dim=1)

        bert_pred = torch.argmax(probs).item()
        bert_conf = torch.max(probs).item()

      
        # FINAL DECISION
        
        if bert_conf > svm_conf:
            final_pred = bert_pred
            confidence = bert_conf
            model_used = "bert"
        else:
            final_pred = svm_pred
            confidence = svm_conf
            model_used = "svm"

        label = "offensive" if int(final_pred) == 1 else "safe"

        
        con = get_connection()
        if con:
            cur = con.cursor()
            try:
                cur.execute(
                    "INSERT INTO comments (comment, label) VALUES (%s, %s)",
                    (text, label)
                )
                con.commit()
            except Exception as db_error:
                con.rollback()
                print("DB Error:", db_error)

        return jsonify({
            "label": label,
            "confidence": round(float(confidence), 3),
            "model": model_used
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500

    finally:
        if cur:
            cur.close()
        if con:
            con.close()


@app.route("/history")
def history():
    con = None
    cur = None
    rows = []

    try:
        filter_type = request.args.get("type")  

        con = get_connection()
        if con:
            cur = con.cursor(dictionary=True)

            if filter_type in ["safe", "offensive"]:
                cur.execute("""
                    SELECT comment, label, created_at
                    FROM comments
                    WHERE label = %s
                    ORDER BY created_at DESC
                """, (filter_type,))
            else:
                cur.execute("""
                    SELECT comment, label, created_at
                    FROM comments
                    ORDER BY created_at DESC
                """)

            rows = cur.fetchall()

    except Exception as e:
        print("History fetch error:", e)

    finally:
        if cur:
            cur.close()
        if con:
            con.close()

    return render_template("history.html", history=rows)



if __name__ == "__main__":
    app.run(debug=True)