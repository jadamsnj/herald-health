// Patient portal wording in English and Spanish. Patients choose their language in the portal header;
// the clinic can also set it on the patient's chart. Texts, questionnaires and the home card come from the
// server in the patient's language already.

export type Lang = "en" | "es";

const EN = {
  loading: "Loading your health summary…",
  tab_home: "This week", tab_readings: "My readings", tab_forms: "Questionnaires", tab_labs: "My labs",
  tab_messages: "Messages", tab_notes: "From my care team", tab_assistant: "Understand my data",
  bp_this_week: "Your blood pressure this week", goal_under: "Goal: under", days_done: "days done", of: "of",
  next_step: "Your next step", message_team: "Message my care team", see_readings: "See all my readings",
  call_911: "For chest pain, trouble breathing, weakness, or trouble speaking, call 911.",
  footer: "This portal is not monitored around the clock. For chest pain, trouble breathing, weakness or confusion, call 911.",
  devices: "Devices & sharing", help: "Help",
  forms_waiting: "Your care team sent you a questionnaire", forms_start: "Start", minutes: "min",
  questions: "questions", forms_none: "No questionnaires right now. Your care team will text you when they send one.",
  question_of: "Question", back: "Back", next: "Next", finish: "Send my answers", choose_all: "Choose all that apply",
  type_answer: "Type your answer", sent_thanks: "Done", back_home: "Back to my home page",
  labs_none: "No lab results yet. Your care team adds them after your lab visit.", labs_latest: "Latest",
  in_range: "In the usual range", high: "Higher than the usual range", low: "Lower than the usual range", no_range: "No range given",
  dexcom_title: "Glucose monitor (Dexcom)", dexcom_connect: "Connect my Dexcom", dexcom_connected: "Connected",
  dexcom_reconnect: "Please connect your Dexcom again so your care team keeps getting your readings.",
  dexcom_disconnect: "Disconnect", dexcom_last: "Time in range on", dexcom_intro: "If you wear a Dexcom G6, G7 or Stelo, share your readings with your care team.",
  dexcom_done: "Your Dexcom is connected. Readings will appear within an hour.",
  dexcom_cancelled: "Dexcom was not connected. You can try again any time.",
  dexcom_failed: "Dexcom could not be connected. Please try again.",
  messages_empty: "Send your care team a message.", write_team: "Write to your care team…", send: "Send", you: "You",
  notes_empty: "Your care team has not shared any notes yet.",
  assistant_intro: "Ask about your own readings. The assistant explains your numbers in plain language. For treatment questions, message your care team.",
  assistant_starters: ["How has my blood pressure been lately?", "What do my numbers mean?", "What should I ask at my next visit?"],
  ask: "Ask", thinking: "Thinking…", ask_placeholder: "Ask a question about your data…",
  signin_title: "Sign in to your portal",
  signin_body: "Enter the mobile number your clinic has on file. We will text you a sign-in link that works for 15 minutes.",
  signin_button: "Text me a link", signin_new: "New to Herald Health? Open the private invitation link from your clinic.",
  bp_14: "Blood pressure, 14-day avg", bp_latest: "Latest blood pressure", rhr_21: "Resting heart rate, 21d", weight: "Weight",
  readings: "readings", no_recent: "No recent readings", no_reading: "No reading yet", home_bp: "Home blood pressure",
  days_14: "14 days", days_30: "30 days", days_90: "90 days", recovery: "Daily recovery from your wearable",
  no_wearable: "No wearable data yet. Connect a device under Devices & sharing.",
  date: "Date", resting_hr: "Resting HR", hrv: "HRV", sleep: "Sleep", source: "Source",
  language: "Español",
};

const ES: typeof EN = {
  loading: "Cargando su resumen de salud…",
  tab_home: "Esta semana", tab_readings: "Mis lecturas", tab_forms: "Cuestionarios", tab_labs: "Mis análisis",
  tab_messages: "Mensajes", tab_notes: "De mi equipo de salud", tab_assistant: "Entender mis datos",
  bp_this_week: "Su presión arterial esta semana", goal_under: "Meta: menos de", days_done: "días hechos", of: "de",
  next_step: "Su siguiente paso", message_team: "Escribir a mi equipo de salud", see_readings: "Ver todas mis lecturas",
  call_911: "Si tiene dolor de pecho, dificultad para respirar, debilidad o dificultad para hablar, llame al 911.",
  footer: "Este portal no se revisa las 24 horas. Si tiene dolor de pecho, dificultad para respirar, debilidad o confusión, llame al 911.",
  devices: "Aparatos y permisos", help: "Ayuda",
  forms_waiting: "Su equipo de salud le envió un cuestionario", forms_start: "Empezar", minutes: "min",
  questions: "preguntas", forms_none: "No tiene cuestionarios ahora. Su equipo de salud le enviará un mensaje de texto cuando le mande uno.",
  question_of: "Pregunta", back: "Atrás", next: "Siguiente", finish: "Enviar mis respuestas", choose_all: "Escoja todas las que apliquen",
  type_answer: "Escriba su respuesta", sent_thanks: "Listo", back_home: "Volver a mi página principal",
  labs_none: "Todavía no hay resultados. Su equipo de salud los agrega después de su visita al laboratorio.", labs_latest: "Último",
  in_range: "Dentro del rango normal", high: "Más alto que el rango normal", low: "Más bajo que el rango normal", no_range: "Sin rango",
  dexcom_title: "Monitor de glucosa (Dexcom)", dexcom_connect: "Conectar mi Dexcom", dexcom_connected: "Conectado",
  dexcom_reconnect: "Por favor conecte su Dexcom otra vez para que su equipo de salud siga recibiendo sus lecturas.",
  dexcom_disconnect: "Desconectar", dexcom_last: "Tiempo en rango el", dexcom_intro: "Si usa un Dexcom G6, G7 o Stelo, comparta sus lecturas con su equipo de salud.",
  dexcom_done: "Su Dexcom está conectado. Las lecturas aparecerán en menos de una hora.",
  dexcom_cancelled: "No se conectó el Dexcom. Puede intentarlo cuando quiera.",
  dexcom_failed: "No se pudo conectar el Dexcom. Intente de nuevo.",
  messages_empty: "Escriba un mensaje a su equipo de salud.", write_team: "Escriba a su equipo de salud…", send: "Enviar", you: "Usted",
  notes_empty: "Su equipo de salud todavía no ha compartido notas.",
  assistant_intro: "Pregunte sobre sus propias lecturas. El asistente explica sus números en palabras sencillas. Para preguntas sobre su tratamiento, escriba a su equipo de salud.",
  assistant_starters: ["¿Cómo ha estado mi presión últimamente?", "¿Qué significan mis números?", "¿Qué debo preguntar en mi próxima cita?"],
  ask: "Preguntar", thinking: "Pensando…", ask_placeholder: "Haga una pregunta sobre sus datos…",
  signin_title: "Entrar a su portal",
  signin_body: "Escriba el número de celular que tiene su clínica. Le enviaremos un enlace por mensaje de texto que sirve por 15 minutos.",
  signin_button: "Enviarme un enlace", signin_new: "¿Es nuevo en Herald Health? Abra el enlace de invitación privada de su clínica.",
  bp_14: "Presión, promedio de 14 días", bp_latest: "Última presión", rhr_21: "Pulso en reposo, 21 días", weight: "Peso",
  readings: "lecturas", no_recent: "Sin lecturas recientes", no_reading: "Todavía no hay lecturas", home_bp: "Presión arterial en casa",
  days_14: "14 días", days_30: "30 días", days_90: "90 días", recovery: "Recuperación diaria de su reloj o pulsera",
  no_wearable: "Todavía no hay datos de su reloj o pulsera. Conecte un aparato en Aparatos y permisos.",
  date: "Fecha", resting_hr: "Pulso", hrv: "VFC", sleep: "Sueño", source: "Fuente",
  language: "English",
};

export const PORTAL_TEXT: Record<Lang, typeof EN> = { en: EN, es: ES };
export type PortalText = typeof EN;

export function savedLang(): Lang | null {
  if (typeof window === "undefined") return null;
  const v = window.localStorage.getItem("herald_lang");
  return v === "es" || v === "en" ? v : null;
}
