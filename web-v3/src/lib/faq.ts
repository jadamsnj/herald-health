// Frequently asked questions for patients (English and Spanish) and for clinic staff (English).
// The clinic hands out the devices and answers medical questions; the Herald team helps with app and device problems.

export interface FaqItem { q: string; a: string }
export interface FaqSection { title: string; items: FaqItem[] }

export const PATIENT_FAQ: Record<"en" | "es", FaqSection[]> = {
  en: [
    { title: "Getting started", items: [
      { q: "What is Herald Health?", a: "Herald Health lets your clinic see the blood pressure and other readings you take at home, so your care team can spot changes early and plan your care between visits." },
      { q: "Who gives me the device?", a: "Your clinic gives you your blood pressure cuff or wearable and helps you connect it the first time. If you get stuck later, call your clinic and they will connect you with the Herald support team." },
      { q: "How do I connect my phone, watch or cuff?", a: "Open the private invitation link your clinic texted you and follow the steps. iPhone and Android users can also install the Herald Health Companion app and type the pairing code from the invitation. You can check what is shared any time under Devices & sharing." },
      { q: "How do I sign in later?", a: "Open the portal and enter the mobile number your clinic has on file. We text you a sign-in link that works for 15 minutes. No password to remember." },
    ] },
    { title: "Taking your blood pressure", items: [
      { q: "How do I get a good reading?", a: "Sit quietly for 5 minutes with your back supported and feet flat. Rest your arm on a table at heart level, with the cuff on bare skin. Skip coffee, exercise and smoking for 30 minutes before. Take 2 readings, 1 minute apart." },
      { q: "How often should I measure?", a: "Unless your care team tells you otherwise: 2 readings in the morning and 2 in the evening, every day. Your home page shows how many days you've done this week." },
      { q: "What is my goal?", a: "Your home page shows your goal. Most people aim for an average under 130/80. Your care team may set a different goal for you." },
      { q: "What if a reading is very high?", a: "If a reading is very high, your care team is alerted right away. If you have chest pain, trouble breathing, weakness, or trouble speaking, call 911. Herald is not watched around the clock." },
    ] },
    { title: "Your information", items: [
      { q: "Who can see my readings?", a: "Only your clinic's care team, and you. Herald does not sell your data. Text messages and phone alerts never include your health details." },
      { q: "Can I stop sharing?", a: "Yes. Go to Devices & sharing to disconnect a device at any time. Readings your clinic already received stay in your record." },
      { q: "What does the assistant do?", a: "It explains your own numbers in plain words. It does not diagnose or change your treatment. For questions about medicine or treatment, message your care team." },
      { q: "Can I use Herald in Spanish?", a: "Yes. Tap Español at the top of the portal. Your texts and questionnaires will be in Spanish too." },
    ] },
    { title: "Questionnaires, labs and glucose", items: [
      { q: "Why did I get a questionnaire?", a: "Your care team uses short questionnaires (about mood, sleep, or how you measure) to understand your health better. They take 1 to 4 minutes. Your answers go only to your care team." },
      { q: "Where are my lab results?", a: "Under My labs, after your care team has reviewed them. Ask your care team what they mean for you." },
      { q: "I wear a Dexcom. Can I share it?", a: "If your clinic uses this feature, a Dexcom card appears on your home page. Tap Connect my Dexcom and sign in to your Dexcom account." },
    ] },
  ],
  es: [
    { title: "Para empezar", items: [
      { q: "¿Qué es Herald Health?", a: "Herald Health permite que su clínica vea la presión arterial y otras lecturas que usted toma en casa, para que su equipo de salud note cambios a tiempo y planee su cuidado entre citas." },
      { q: "¿Quién me da el aparato?", a: "Su clínica le da el aparato para la presión o el reloj y le ayuda a conectarlo la primera vez. Si después tiene problemas, llame a su clínica y ellos lo comunicarán con el equipo de apoyo de Herald." },
      { q: "¿Cómo conecto mi teléfono, reloj o aparato de presión?", a: "Abra el enlace de invitación privada que su clínica le envió por mensaje de texto y siga los pasos. En iPhone y Android también puede instalar la aplicación Herald Health Companion y escribir el código de la invitación. Puede ver lo que comparte en Aparatos y permisos." },
      { q: "¿Cómo entro después?", a: "Abra el portal y escriba el número de celular que tiene su clínica. Le enviamos un enlace por mensaje de texto que sirve por 15 minutos. No necesita contraseña." },
    ] },
    { title: "Cómo tomarse la presión", items: [
      { q: "¿Cómo obtengo una buena lectura?", a: "Siéntese tranquilo 5 minutos con la espalda apoyada y los pies planos. Apoye el brazo en una mesa a la altura del corazón, con el brazalete sobre la piel. Evite el café, el ejercicio y fumar 30 minutos antes. Tome 2 lecturas, con 1 minuto de diferencia." },
      { q: "¿Cada cuánto me mido?", a: "A menos que su equipo de salud le diga otra cosa: 2 lecturas en la mañana y 2 en la noche, todos los días. Su página principal muestra cuántos días lleva esta semana." },
      { q: "¿Cuál es mi meta?", a: "Su página principal muestra su meta. La mayoría busca un promedio de menos de 130/80. Su equipo de salud puede darle una meta diferente." },
      { q: "¿Y si una lectura sale muy alta?", a: "Si una lectura sale muy alta, su equipo de salud recibe un aviso de inmediato. Si tiene dolor de pecho, dificultad para respirar, debilidad o dificultad para hablar, llame al 911. Herald no se revisa las 24 horas." },
    ] },
    { title: "Su información", items: [
      { q: "¿Quién puede ver mis lecturas?", a: "Solo el equipo de salud de su clínica, y usted. Herald no vende sus datos. Los mensajes de texto y avisos nunca incluyen detalles de su salud." },
      { q: "¿Puedo dejar de compartir?", a: "Sí. En Aparatos y permisos puede desconectar un aparato cuando quiera. Las lecturas que su clínica ya recibió se quedan en su expediente." },
      { q: "¿Qué hace el asistente?", a: "Explica sus propios números con palabras sencillas. No da diagnósticos ni cambia su tratamiento. Para preguntas sobre medicinas o tratamiento, escriba a su equipo de salud." },
      { q: "¿Puedo usar Herald en español?", a: "Sí. Toque Español arriba en el portal. Sus mensajes de texto y cuestionarios también llegarán en español." },
    ] },
    { title: "Cuestionarios, análisis y glucosa", items: [
      { q: "¿Por qué recibí un cuestionario?", a: "Su equipo de salud usa cuestionarios cortos (sobre el ánimo, el sueño o cómo se mide la presión) para entender mejor su salud. Toman de 1 a 4 minutos. Sus respuestas solo las ve su equipo de salud." },
      { q: "¿Dónde están mis resultados de laboratorio?", a: "En Mis análisis, después de que su equipo de salud los revise. Pregunte a su equipo qué significan para usted." },
      { q: "Uso un Dexcom. ¿Lo puedo compartir?", a: "Si su clínica usa esta función, verá una tarjeta de Dexcom en su página principal. Toque Conectar mi Dexcom y entre a su cuenta de Dexcom." },
    ] },
  ],
};

export const STAFF_FAQ: FaqSection[] = [
  { title: "Getting patients started", items: [
    { q: "How do I enroll a patient?", a: "Add the patient and send the invitation from Connections. The clinic hands the patient their cuff or wearable and helps them open the invitation and pair it the first time. The Herald support team handles app and device problems after that; patients reach them through the clinic." },
    { q: "Which devices work?", a: "Apple Watch and other Apple Health or Health Connect devices through the Companion app, WHOOP and other cloud wearables through Connections, Bluetooth blood pressure cuffs, and Dexcom CGMs (patients connect Dexcom from their portal)." },
    { q: "Can patients use Herald in Spanish?", a: "Yes. Set the patient's language on their chart, or the patient taps Español in the portal. Their texts, questionnaires, home page and the Companion app follow it. Staff screens stay in English, and messages you write are sent as written." },
  ] },
  { title: "Daily work", items: [
    { q: "What should I look at first each morning?", a: "The Worklist at 7 AM, sorted by what needs action. Each row ends in one next step: review alert, plan follow-up, send reminder. Patients without recent readings are listed as missing, never as normal." },
    { q: "Who gets paged for a very high reading?", a: "Whoever is set as On call under Admin, Staff. A very high reading (180/120 by default) pages them right away. A 14 to 21 day rising trend sends a soft ping to the care coordinator, then a daily reminder while it lasts." },
    { q: "Can I change a patient's BP goal?", a: "Yes. The clinic goal defaults to 130/80 and admins can change it. On a patient's chart, choose Change next to the goal to set an individual one (for example for an older or frail patient), or go back to the clinic goal." },
    { q: "What does the AI do?", a: "It explains a patient's own data to them and drafts replies for staff to edit. It never sends anything on its own, never diagnoses and never changes treatment. It is switched off until the clinic's AWS agreement (BAA) is signed." },
  ] },
  { title: "Assessments, labs and glucose", items: [
    { q: "How do I send a questionnaire?", a: "Open the patient's chart, Assessments, choose the questionnaire and whether it repeats. The patient gets a text with a portal link (no health details in the text). A PHQ-9 self-harm answer or urgent symptoms page the on-call person and create a same-day task." },
    { q: "We already did these questionnaires on paper. Can we bring them in?", a: "Yes. On the chart choose File a past result: pick the form, the date and the score, and attach the scan if you have it. To bring in many at once, use Import on the Assessments page with a CSV (patient MRN or Herald id, form, date, score). Patients are matched by MRN or id, never by name, and you preview before anything is saved." },
    { q: "How do lab results get in?", a: "Three ways: pulled from the EHR automatically each morning when the EHR is connected, uploaded as a PDF (Quest, Labcorp and most other lab reports are read), or typed in by hand. Values read from a PDF wait as drafts until a staff member checks them against the report and confirms." },
    { q: "What do the glucose numbers mean?", a: "They follow the international consensus on CGM: time in range 70 to 180 mg/dL (goal over 70%), time below 70 (goal under 4%) and below 54 (under 1%), variability (CV, goal 36% or less) and GMI, an estimate of A1c." },
  ] },
  { title: "Running the clinic", items: [
    { q: "What is the cohort dashboard for?", a: "It shows how your whole panel, or a slice of it (tag, clinician, age), is doing: the share of patients under their BP goal, BP categories, who is trending up, reading adherence (16 or more days of 30), overdue follow-ups, wearables, labs, PHQ-9 and CGM, with an 8-week trend." },
    { q: "How do I add or remove staff?", a: "Admins use Admin, Staff. Invite someone with their email and role (admin, clinician or care coordinator) and their alert duty. They get an email with a temporary password. Deactivating someone turns off their sign-in at once; their notes and history stay." },
    { q: "Which questionnaires can staff send?", a: "Admins choose the clinic's list under Admin, Assessments. Free-to-use instruments are included (PHQ-2, PHQ-9, GAD-7, AUDIT-C) plus Herald forms for the BP program and sleep. Licensed instruments are added once the clinic confirms its license." },
    { q: "Who do we call for help?", a: "For app, device or account problems, contact the Herald support team. For anything clinical, follow your clinic's own protocols." },
  ] },
];
