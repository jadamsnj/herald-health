"""Patient-facing language: English (default) and Spanish.

Each patient has a preferred language (set by the clinic, or by the patient in the portal). Everything
Herald says to the patient follows it: the portal's home card, texts (invitation, sign-in, questionnaire),
questionnaire wording, lab names, messages notices and the data assistant's answers. Staff screens stay
in English, and staff-written notes and messages are shown as written.

PHQ-9, PHQ-2 and GAD-7 use the Spanish (US) wording published by the instruments' authors with the
English versions (phqscreeners.com). Verify against the official files before clinical use; Herald's own
forms were translated for a 6th-grade reading level. Clinic-made forms are shown as the clinic wrote them."""
from typing import Any, Dict

LANGUAGES = {"en": "English", "es": "Español"}


def lang_of(patient) -> str:
    value = getattr(patient, "preferred_language", None) or "en"
    return value if value in LANGUAGES else "en"


TEXT: Dict[str, Dict[str, str]] = {
    "home.first": {"en": "Take your first blood pressure reading today. Sit quietly for 5 minutes first.",
                   "es": "Tómese la presión arterial hoy por primera vez. Siéntese tranquilo 5 minutos antes."},
    "home.today": {"en": "Take today's readings: 2 in the morning and 2 in the evening.",
                   "es": "Tome sus lecturas de hoy: 2 en la mañana y 2 en la noche."},
    "home.tomorrow": {"en": "Nice work today. Take your readings again tomorrow morning.",
                      "es": "Buen trabajo hoy. Vuelva a tomar sus lecturas mañana en la mañana."},
    "home.full_week": {"en": "You measured every day this week. Keep it up.",
                       "es": "Se midió todos los días esta semana. ¡Siga así!"},
    "home.none": {"en": "No readings this week yet.", "es": "Todavía no hay lecturas esta semana."},
    "home.at_goal": {"en": "Your average is at your goal.", "es": "Su promedio está dentro de su meta."},
    "home.above": {"en": "Your average is above your goal. Your care team reviews your readings every morning.",
                   "es": "Su promedio está por encima de su meta. Su equipo de salud revisa sus lecturas cada mañana."},
    "home.very_high": {"en": "You had a very high reading. Your care team was alerted right away and will contact you. "
                             "If you have chest pain, trouble breathing, weakness, or trouble speaking, call 911 now.",
                       "es": "Tuvo una lectura muy alta. Su equipo de salud recibió un aviso y se comunicará con usted. "
                             "Si tiene dolor de pecho, dificultad para respirar, debilidad o dificultad para hablar, llame al 911 ahora."},
    "messages.notice": {"en": "Messages are read during clinic hours. For emergencies call 911.",
                        "es": "Los mensajes se leen en horario de la clínica. En una emergencia, llame al 911."},
    "assistant.disclaimer": {"en": "This explains your own readings. It is not medical advice or a diagnosis. For urgent symptoms "
                                   "call 911. For questions about treatment, message your care team.",
                             "es": "Esto explica sus propias lecturas. No es un consejo médico ni un diagnóstico. Si tiene síntomas "
                                   "urgentes, llame al 911. Para preguntas sobre su tratamiento, escriba a su equipo de salud."},
    "sms.invite": {"en": "Your private Herald Health invitation: {link}",
                   "es": "Su invitación privada a Herald Health: {link}"},
    "sms.signin": {"en": "Your Herald Health sign-in link (expires in 15 minutes): {link}",
                   "es": "Su enlace para entrar a Herald Health (vence en 15 minutos): {link}"},
    "sms.assessment": {"en": "Your care team sent you a short questionnaire. Open your portal to answer: {link}",
                       "es": "Su equipo de salud le envió un cuestionario corto. Abra su portal para responder: {link}"},
    "assessment.thanks": {"en": "Thank you. Your care team will review your answers.",
                          "es": "Gracias. Su equipo de salud revisará sus respuestas."},
    "assessment.crisis": {"en": "If you are thinking about hurting yourself, call or text 988 (Suicide & Crisis Lifeline) now, "
                                "or call 911. Your care team has been told and will reach out to you.",
                          "es": "Si está pensando en hacerse daño, llame o envíe un mensaje de texto al 988 (Línea de Prevención "
                                "del Suicidio y Crisis; oprima 2 para español) ahora, o llame al 911. Su equipo de salud ya "
                                "fue avisado y se comunicará con usted."},
    "assessment.symptoms": {"en": "Call 911 now if you have chest pain, trouble breathing, weakness, or trouble speaking. "
                                  "Your care team has been told.",
                            "es": "Llame al 911 ahora si tiene dolor de pecho, dificultad para respirar, debilidad o dificultad "
                                  "para hablar. Su equipo de salud ya fue avisado."},
    "labs.note": {"en": "Ranges are the lab's usual ranges. Ask your care team what your results mean for you.",
                  "es": "Los rangos son los rangos normales del laboratorio. Pregunte a su equipo de salud qué significan sus resultados para usted."},
}


def t(lang: str, key: str, **values) -> str:
    entry = TEXT[key]
    return entry.get(lang, entry["en"]).format(**values)


ASSISTANT_LANGUAGE = {"es": "Answer in clear, simple Spanish (Latin American, 6th-grade reading level), using usted."}

LAB_PLAIN_ES = {
    "4548-4": "Azúcar promedio en la sangre (A1c)", "1558-6": "Azúcar en la sangre en ayunas", "2345-7": "Azúcar en la sangre",
    "2093-3": "Colesterol total", "13457-7": "Colesterol LDL (\"malo\")", "2085-9": "Colesterol HDL (\"bueno\")",
    "2571-8": "Triglicéridos", "2160-0": "Función de los riñones (creatinina)",
    "33914-3": "Filtración de los riñones (eGFR)", "9318-7": "Proteína en la orina (UACR)", "2823-3": "Potasio",
    "2951-2": "Sodio", "3094-0": "Desechos en la sangre (BUN)", "1742-6": "Enzima del hígado (ALT)",
    "3016-3": "Tiroides (TSH)",
}

# ---------- questionnaires ----------

FREQ_ES = {0: "Ningún día", 1: "Varios días", 2: "Más de la mitad de los días", 3: "Casi todos los días"}
YES_NO_ES = {1: "Sí", 0: "No"}
PHQ_STEM_ES = "Durante las últimas 2 semanas, ¿qué tan seguido ha tenido molestias debido a los siguientes problemas?"
PHQ9_ES = [
    "Poco interés o placer en hacer cosas",
    "Se ha sentido decaído(a), deprimido(a) o sin esperanzas",
    "Ha tenido dificultad para quedarse o permanecer dormido(a), o ha dormido demasiado",
    "Se ha sentido cansado(a) o con poca energía",
    "Sin apetito o ha comido en exceso",
    "Se ha sentido mal con usted mismo(a) — o que es un fracaso o que ha quedado mal con usted mismo(a) o con su familia",
    "Ha tenido dificultad para concentrarse en ciertas actividades, tales como leer el periódico o ver la televisión",
    "¿Se ha movido o hablado tan lento que otras personas podrían haberlo notado? o lo contrario — muy inquieto(a) o "
    "agitado(a) que ha estado moviéndose mucho más de lo normal",
    "Pensamientos de que estaría mejor muerto(a) o de lastimarse de alguna manera",
]
GAD7_STEM_ES = "Durante las últimas 2 semanas, ¿con qué frecuencia le han molestado los siguientes problemas?"
GAD7_ES = [
    "Se ha sentido nervioso(a), ansioso(a) o con los nervios de punta",
    "No ha sido capaz de parar o controlar su preocupación",
    "Se ha preocupado demasiado por motivos diferentes",
    "Ha tenido dificultad para relajarse",
    "Se ha sentido tan inquieto(a) que no ha podido quedarse quieto(a)",
    "Se ha molestado o irritado fácilmente",
    "Ha tenido miedo de que algo terrible fuera a pasar",
]
DIFFICULTY_ES = {"text": "Si marcó cualquiera de los problemas, ¿qué tanta dificultad le han dado estos problemas para hacer "
                         "su trabajo, encargarse de las tareas del hogar, o llevarse bien con otras personas?",
                 "options": {0: "No ha sido difícil", 1: "Un poco difícil", 2: "Muy difícil", 3: "Extremadamente difícil"}}
SYMPTOMS_ES = {"Chest pain": "Dolor de pecho", "Shortness of breath": "Falta de aire", "Severe headache": "Dolor de cabeza fuerte",
               "Vision changes": "Cambios en la vista", "Weakness or numbness": "Debilidad o adormecimiento",
               "Trouble speaking": "Dificultad para hablar", "none": "Ninguno de estos"}
HISTORY_ES = {"Heart attack": "Ataque al corazón", "Stroke": "Derrame cerebral", "Kidney disease": "Enfermedad de los riñones",
              "Diabetes": "Diabetes", "Heart failure": "Insuficiencia cardíaca", "Sleep apnea": "Apnea del sueño",
              "None of these": "Ninguno de estos"}

FORMS_ES: Dict[str, Dict[str, Any]] = {
    "phq2": {"name": "Cuestionario de ánimo (PHQ-2)", "stem": PHQ_STEM_ES,
             "questions": {f"phq{i + 1}": {"text": PHQ9_ES[i], "options": FREQ_ES} for i in range(2)}},
    "phq9": {"name": "Cuestionario de ánimo (PHQ-9)", "stem": PHQ_STEM_ES,
             "questions": {**{f"phq{i + 1}": {"text": PHQ9_ES[i], "options": FREQ_ES} for i in range(9)},
                           "difficulty": DIFFICULTY_ES}},
    "gad7": {"name": "Cuestionario de ansiedad (GAD-7)", "stem": GAD7_STEM_ES,
             "questions": {**{f"gad{i + 1}": {"text": GAD7_ES[i], "options": FREQ_ES} for i in range(7)},
                           "difficulty": DIFFICULTY_ES}},
    "auditc": {"name": "Consumo de alcohol (AUDIT-C)", "questions": {
        "a1": {"text": "¿Con qué frecuencia toma una bebida que contiene alcohol?",
               "options": {0: "Nunca", 1: "Una vez al mes o menos", 2: "De 2 a 4 veces al mes", 3: "De 2 a 3 veces a la semana",
                           4: "4 o más veces a la semana"}},
        "a2": {"text": "¿Cuántas bebidas con alcohol suele tomar en un día típico en que bebe?",
               "options": {0: "1 o 2", 1: "3 o 4", 2: "5 o 6", 3: "De 7 a 9", 4: "10 o más"}},
        "a3": {"text": "¿Con qué frecuencia toma seis o más bebidas en una sola ocasión?",
               "options": {0: "Nunca", 1: "Menos de una vez al mes", 2: "Una vez al mes", 3: "Una vez a la semana",
                           4: "Todos o casi todos los días"}}}},
    "bp_technique": {"name": "Cómo se toma la presión en casa", "questions": {
        f"t{i + 1}": {"text": text, "options": YES_NO_ES} for i, text in enumerate([
            "¿Se sienta tranquilo 5 minutos antes de medirse?",
            "¿Tiene la espalda apoyada y los pies planos en el piso?",
            "¿Tiene el brazo apoyado en una mesa, más o menos a la altura del corazón?",
            "¿Se pone el brazalete sobre la piel, no sobre la manga?",
            "¿Evita el café, el ejercicio y fumar 30 minutos antes de medirse?",
            "¿Toma 2 lecturas, con 1 minuto de diferencia, cada vez?"])}},
    "htn_intake": {"name": "Inicio del programa de presión arterial", "questions": {
        "symptoms_now": {"text": "¿Tiene alguno de estos síntomas ahora mismo?", "options": SYMPTOMS_ES},
        "diagnosed": {"text": "¿Algún médico le ha dicho que tiene la presión alta?",
                      "options": {"yes": "Sí", "no": "No", "unsure": "No estoy seguro(a)"}},
        "medicines": {"text": "¿Qué medicinas para la presión toma y cada cuánto? (Déjelo en blanco si no toma ninguna.)"},
        "missed_doses": {"text": "En los últimos 7 días, ¿cuántos días no tomó alguna medicina para la presión?"},
        "history": {"text": "¿Alguna vez ha tenido alguno de estos?", "options": HISTORY_ES},
        "smoking": {"text": "¿Fuma o usa vapeador?", "options": {"never": "Nunca", "former": "Antes sí", "current": "Sí, ahora"}},
        "cuff": {"text": "¿Qué aparato usa para tomarse la presión en casa? (La marca, si la sabe.)"}}},
    "lifestyle": {"name": "Hábitos de vida", "questions": {
        "salt": {"text": "¿Con qué frecuencia come alimentos salados (papitas, carnes frías, sopas de lata, comida rápida)?",
                 "options": {"rarely": "Casi nunca", "weekly": "Unas veces a la semana", "daily": "Todos los días"}},
        "active_days": {"text": "La semana pasada, ¿cuántos días caminó o hizo ejercicio por lo menos 30 minutos?"},
        "sleep_hours": {"text": "¿Cuántas horas duerme en una noche normal, más o menos?"},
        "stress": {"text": "¿Qué tan estresado(a) se ha sentido esta semana? (0 = nada, 10 = muchísimo)"}}},
    "sleep_check": {"name": "Revisión del sueño", "questions": {
        "hours": {"text": "¿Cuántas horas duerme en una noche normal, más o menos?"},
        "quality": {"text": "¿Qué tan bien duerme normalmente?", "options": {"good": "Bien", "fair": "Más o menos", "poor": "Mal"}},
        "snore": {"text": "¿Ronca fuerte, o alguien le ha dicho que ronca?", "options": YES_NO_ES},
        "stop_breathing": {"text": "¿Alguien lo ha visto dejar de respirar, ahogarse o jadear mientras duerme?", "options": YES_NO_ES},
        "sleepy": {"text": "¿Se siente cansado(a) o con sueño durante el día, aunque haya dormido toda la noche?", "options": YES_NO_ES},
        "doze_driving": {"text": "En el último mes, ¿se ha quedado dormido(a) manejando o sentado(a) sin moverse?",
                         "options": YES_NO_ES}}},
}


def localize_form(form: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """The form as the patient sees it. Answer values never change, only the words."""
    es = FORMS_ES.get(form.get("key", "")) if lang == "es" else None
    if not es:
        return form
    questions = []
    for q in form["questions"]:
        tr = es["questions"].get(q["id"], {})
        q = dict(q)
        if "text" in tr:
            q["text"] = tr["text"]
        if "stem" in q and es.get("stem"):
            q["stem"] = es["stem"]
        if "options" in q and "options" in tr:
            q["options"] = [{"value": o["value"], "label": tr["options"].get(o["value"], o["label"])} for o in q["options"]]
        questions.append(q)
    return {**form, "name": es["name"], "questions": questions}
