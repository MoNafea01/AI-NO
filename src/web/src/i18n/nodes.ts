// Arabic names and descriptions of the nodes of app/core/components.json, by their `name`. Each entry keeps the
// English display name too: a node is stored with it, and that is not a name its user chose.
import { language } from ".";

const AR: Record<string, [english: string, name: string, description: string]> = {
  data_loader: ["Data Loader", "محمّل البيانات", "يحمّل مجموعة بيانات مدمجة أو جدولًا (CSV أو TSV أو Excel) أو ملف zip: مجلد صور لكل فئة، أو X وy المنزَّلين من محمّل بيانات آخر."],
  node_loader: ["Loader", "المحمّل", "يحمّل نتيجة محفوظة سابقًا، فلا يلزم تشغيل شيء لأجلها من جديد. تعود كل مخرجات العقدة التي حُفظت معًا كما كانت."],
  node_saver: ["Saver", "الحافظ", "يحفظ نتيجة العقدة الموصولة مع كل تشغيل، مكان ما حفظه سابقًا. تجدها في تبويب «المحفوظة» لاستخدامها دون تشغيل العقدة."],
  linear_regression: ["Linear Regression", "الانحدار الخطي", "نموذج انحدار بسيط يلائم علاقة خطية بين الخصائص والقيمة المستهدفة."],
  ridge: ["Ridge Regression", "انحدار Ridge", "انحدار خطي بتنظيم L2 يمنع فرط الملاءمة بمعاقبة المعاملات الكبيرة."],
  lasso: ["Lasso Regressor", "انحدار Lasso", "انحدار خطي بتنظيم L1 يجعل بعض المعاملات صفرًا."],
  elastic_net: ["Elastic Net", "Elastic Net", "يجمع تنظيمي L1 وL2 للموازنة بين اختيار الخصائص وتقليص المعاملات."],
  sgd_regression: ["Sgd Regression", "انحدار SGD", "انحدار خطي يُدرَّب بالانحدار التدرّجي العشوائي، للبيانات الكبيرة."],
  logistic_regression: ["Logistic Regression", "الانحدار اللوجستي", "نموذج خطي يقدّر احتمال كل فئة، ويعمل مع فئتين أو أكثر."],
  ridge_classifier: ["Ridge Classifier", "مصنّف Ridge", "نموذج خطي للتصنيف بتنظيم L2 يمنع فرط الملاءمة."],
  sgd_classifier: ["Sgd Classifier", "مصنّف SGD", "نموذج خطي للتصنيف يُدرَّب بالانحدار التدرّجي العشوائي."],
  svr: ["SVR", "SVR", "انحدار المتجهات الداعمة."],
  svc: ["SVC", "SVC", "تصنيف المتجهات الداعمة."],
  decision_tree_regressor: ["Regression Tree", "شجرة انحدار", "نموذج انحدار غير خطي يقسّم البيانات بقواعد قرار متدرجة."],
  decision_tree_classifier: ["Classification Tree", "شجرة تصنيف", "نموذج تصنيف غير خطي يقسّم البيانات بقواعد قرار متدرجة."],
  random_forest_regressor: ["Random Forest Regressor", "انحدار الغابة العشوائية", "يجمع أشجار قرار كثيرة لتحسين التنبؤ وتقليل فرط الملاءمة."],
  random_forest_classifier: ["Random Forest Classifier", "مصنّف الغابة العشوائية", "يجمع أشجار قرار كثيرة لتحسين التصنيف وتقليل فرط الملاءمة."],
  gradient_boosting_regressor: ["Gradient Boosting Regressor", "انحدار التعزيز التدرّجي", "يبني أشجار قرار متتابعة، تصحح كل منها أخطاء ما قبلها."],
  gradient_boosting_classifier: ["Gradient Boosting Classifier", "مصنّف التعزيز التدرّجي", "يبني أشجار قرار متتابعة، تصحح كل منها أخطاء ما قبلها."],
  adaboost_regressor: ["AdaBoost Regressor", "انحدار AdaBoost", "يجمع متعلمات ضعيفة كثيرة في متنبئ قوي."],
  adaboost_classifier: ["AdaBoost Classifier", "مصنّف AdaBoost", "يجمع متعلمات ضعيفة كثيرة في مصنّف قوي."],
  bagging_regressor: ["Bagging Regressor", "انحدار Bagging", "يجمع متعلمات ضعيفة كثيرة في متنبئ قوي."],
  bagging_classifier: ["Bagging Classifier", "مصنّف Bagging", "يجمع متعلمات ضعيفة كثيرة في مصنّف قوي."],
  gaussian_nb: ["Gaussian Naïve Bayes", "بايز البسيط الغاوسي", "مصنّف احتمالي بسيط على نظرية بايز يفترض استقلال الخصائص."],
  multinomial_nb: ["Multinomial Naïve Bayes", "بايز البسيط متعدد الحدود", "مصنّف على نظرية بايز يفترض استقلال الخصائص، يناسب البيانات العددية المنفصلة."],
  bernoulli_nb: ["Bernoulli Naïve Bayes", "بايز البسيط البرنولي", "مصنّف على نظرية بايز يفترض استقلال الخصائص، يناسب البيانات الثنائية."],
  knn_classifier: ["K-Nearest Neighbors Classifier", "مصنّف أقرب الجيران", "طريقة لامعلمية تحكم بحسب أقرب الأمثلة."],
  knn_regressor: ["K-Nearest Neighbors Regressor", "انحدار أقرب الجيران", "طريقة لامعلمية تتنبأ بحسب أقرب الأمثلة."],
  standard_scaler: ["Standard Scaler", "المقياس المعياري", "يوحّد الخصائص بمتوسط صفر وتباين واحد."],
  maxabs_scaler: ["Maxabs Scaler", "مقياس القيمة المطلقة العظمى", "يقيس الخصائص بأكبر قيمة مطلقة لها، ويحافظ على تناثرها."],
  robust_scaler: ["Robust Scaler", "المقياس المتين", "يقيس الخصائص بإحصاءات لا تتأثر كثيرًا بالقيم الشاذة."],
  minmax_scaler: ["Minmax Scaler", "مقياس الأدنى والأقصى", "يقيس الخصائص إلى مجال ثابت، عادةً [0, 1]."],
  normalizer: ["Normalizer", "المطبِّع", "يقيس كل صف ليصير معياره واحدًا."],
  label_encoder: ["Label Encoder", "مرمّز التسميات", "يرمّز تسميات الهدف أعدادًا صحيحة."],
  onehot_encoder: ["Onehot Encoder", "مرمّز One-hot", "يرمّز الخصائص الفئوية متجهًا فيه واحد وأصفار."],
  ordinal_encoder: ["Ordinal Encoder", "المرمّز الترتيبي", "يرمّز الخصائص الفئوية أعدادًا ترتيبية."],
  label_binarizer: ["Label Binarizer", "مثنّي التسميات", "يرمّز تسميات الهدف مصفوفة ثنائية."],
  simple_imputer: ["Simple Imputer", "معوّض القيم البسيط", "يملأ القيم الناقصة بطرق بسيطة."],
  knn_imputer: ["KNN Imputer", "معوّض أقرب الجيران", "يملأ القيم الناقصة بالاستعانة بأقرب الجيران."],
  binarizer: ["Binarizer", "المثنّي", "يحوّل الخصائص إلى قيم ثنائية."],
  model_fitter: ["Model Fitter", "مدرّب النموذج", "يدرّب نموذج تعلّم آلة على مجموعة بيانات."],
  predictor: ["Model Predictor", "متنبئ النموذج", "يولّد التنبؤات من نموذج مدرَّب."],
  preprocessor_fitter: ["Preprocessor Fitter", "ملائم المعالج", "يلائم معالج بيانات على مجموعة بيانات."],
  preprocessor_transformer: ["Data Transformer", "محوّل البيانات", "يطبّق معالجًا مُلاءَمًا على مجموعة بيانات."],
  fit_transform_preprocessor: ["Fit Transform Preprocessor", "ملاءمة وتحويل", "يلائم معالجًا على البيانات ويحوّلها."],
  evaluator: ["Model Evaluator", "مقيّم النموذج", "يقيّم أداء نموذج مدرَّب."],
  train_test_splitter: ["Train Test Split", "تقسيم التدريب والاختبار", "يقسّم البيانات إلى مجموعتي تدريب واختبار."],
  input_layer: ["Input Layer", "طبقة الإدخال", "طبقة إدخال الشبكة العصبية."],
  conv2d_layer: ["Conv2D Layer", "طبقة الالتفاف Conv2D", "طبقة تستخرج خصائص الصورة."],
  dense_layer: ["Dense Layer", "الطبقة الكثيفة", "طبقة كاملة الاتصال في الشبكة العصبية."],
  maxpool2d_layer: ["MaxPooling2D Layer", "طبقة التجميع MaxPooling2D", "طبقة تأخذ أكبر قيمة من كل منطقة."],
  dropout_layer: ["DropOut Layer", "طبقة الإسقاط", "تزيل وصلات مؤقتًا أثناء تدريب النموذج."],
  flatten_layer: ["Flatten Layer", "طبقة التسطيح", "طبقة تسطّح المدخلات."],
  batchnorm_layer: ["Batch Normalization Layer", "طبقة تطبيع الدفعات", "تبقي الأرقام داخل الشبكة في مجال ثابت، فتتعلم أسرع."],
  sequential_model: ["Network Builder", "باني الشبكة", "نموذج شبكة عصبية تُرصّ طبقاته بالتتابع."],
  model_compiler: ["Network Compiler", "مجمّع الشبكة", "يجمّع الشبكة العصبية."],
  nn_fitter: ["Network Fitter", "مدرّب الشبكة", "يدرّب شبكة عصبية مجمَّعة، على المعالج أو على GPU."],
  feature_extractor: ["Feature Extractor", "مستخرج الخصائص", "يعطي ما تراه شبكة مدرَّبة في البيانات ليقرر نموذج آخر. استخدمه للجمع بين شبكة ونموذج تقليدي."],
  splitter: ["Splitter", "المقسِّم", "يقسّم البيانات إلى مجموعات منفصلة، مثل التدريب والاختبار."],
  joiner: ["Joiner", "الدامج", "يدمج مجموعات بيانات في مجموعة واحدة."],
  subflow_input: ["Subflow Input", "مدخل التدفق الفرعي", "شيء يأخذه التدفق الفرعي من سير العمل الذي يستخدمه. سمِّه وصِل به شيئًا لتجربة التدفق."],
  subflow_output: ["Subflow Output", "مخرج التدفق الفرعي", "شيء يعطيه التدفق الفرعي لسير العمل. لا يُنشر إلا ما يؤدي إلى مخرج."],
  inference_request: ["Request", "الطلب", "ما يرسله البرنامج: صفوف بهذه الأعمدة، أو صورة. والعينة لتجربة التدفق."],
  inference_trained: ["Trained", "المدرَّب", "نموذج مدرَّب أو معالج مُلاءَم ثم محفوظ. لا يتعلم هنا شيئًا."],
  inference_response: ["Response", "الاستجابة", "ما يتلقاه البرنامج."],
};

/** The Arabic name of a type of node, unless this node was given a name of its own. */
export function typeName(type: string, own?: string | null): string | undefined {
  const known = language === "ar" ? AR[type] : undefined;
  return known && (!own || own === type || own === known[0]) ? known[1] : undefined;
}

/** A type of the catalog in the language in use; what has no translation stays in English. */
export const componentName = (c: { name: string; displayed_name: string }) => typeName(c.name) ?? c.displayed_name;
export const componentText = (c: { name: string; description?: string | null }) =>
  (language === "ar" ? AR[c.name]?.[2] : undefined) ?? c.description ?? "";

// The ports of the catalog, as they are shown. Names like "X train" are written so in code and stay.
const PORTS: Record<string, string> = {
  Data: "البيانات",
  Model: "النموذج",
  "Fitted Model": "النموذج المدرَّب",
  "Fitted model": "النموذج المدرَّب",
  Preprocessor: "المعالج",
  "Fitted Preprocessor": "المعالج المُلاءَم",
  Predictions: "التنبؤات",
  "Transformed Data": "البيانات المحوَّلة",
  "Transformed data": "البيانات المحوَّلة",
  "Evaluation results": "نتائج التقييم",
};
export const portName = (english: string) => (language === "ar" ? (PORTS[english] ?? english) : english);

/** A model that the server names in English, such as on the card of a project. */
export const modelName = (english: string) =>
  language !== "ar" ? english : english === "Neural network" ? "شبكة عصبية" : (Object.values(AR).find(([known]) => known === english)?.[1] ?? english);
