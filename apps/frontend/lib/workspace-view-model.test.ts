import assert from "node:assert/strict";
import test from "node:test";

import { getCitationDocumentType, getConsultationTitle } from "./workspace-view-model";

test("builds a concise consultation title from a medicine question", () => {
  assert.equal(
    getConsultationTitle(
      "¿El ibuprofeno 200 mg está incluido como medicamento de venta sin receta?",
    ),
    "Ibuprofeno 200 mg",
  );
  assert.equal(
    getConsultationTitle("¿Qué precauciones tiene el clotrimazol 1%?"),
    "Clotrimazol 1%",
  );
  assert.equal(getConsultationTitle(), "Nueva consulta");
});

test("classifies citation filenames using available metadata", () => {
  assert.equal(
    getCitationDocumentType("IBUPROFENO_TabletaRecubierta.pdf"),
    "Ficha técnica",
  );
  assert.equal(
    getCitationDocumentType("IBUPROFENO_Inserto.pdf"),
    "Inserto",
  );
  assert.equal(
    getCitationDocumentType("IBUPROFENO_Rotulado.pdf"),
    "Rotulado",
  );
});
