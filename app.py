from flask import Flask, render_template, request, jsonify
import config
from agent import planner
from agent import tools

app = Flask(__name__)

example_questions = [
    "Where does the FTW cropland map most disagree with FAOSTAT's reported cropland area, by country?",
    "Does model confidence predict the disagreement with FAOSTAT?",
    "Compare the field map against CropHarvest ground labels and report the agreement rate.",
    "List the crops FAOSTAT reports for Kenya in 2020 with area harvested.",
    "Rank FTW parcels in Nigeria by lowest confidence.",
    "Find districts where confidence is low and FTW and FAOSTAT disagree.",
]

@app.route("/")
def index():
    model_ready = bool(config.gemini_api_key)
    return render_template("index.html", examples=example_questions,
                           model_ready=model_ready)

@app.route("/ask", methods=["POST"])
def ask():
    payload = request.get_json(force=True)
    question = (payload or {}).get("question", "").strip()
    if not question:
        return jsonify({"error": "Please enter a question."}), 400
    answer = planner.answer_question(question)
    return jsonify(answer)

@app.route("/schema")
def schema():
    return jsonify(tools.get_database_schema())

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(config.__dict__.get("web_port", 8000)), debug=False)
