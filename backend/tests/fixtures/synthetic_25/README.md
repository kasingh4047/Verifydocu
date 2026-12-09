# Synthetic document fixtures (25 cases)

Fictional test mockups supplied with the project's synthetic test dataset
(`DocuVerify_Synthetic_Test_Data`, see `SOURCE_README.txt`). Every image is marked
"SYNTHETIC SAMPLE - NOT VALID" / "NOT AN OFFICIAL DOCUMENT". They are not replicas of
official documents and contain no real identifiers.

`README_and_test_manifest.csv` lists the selected type, actual type, condition and the
expected outcomes. `tests/test_document_type.py` checks the document-type outcome of every
case. Passing them does not demonstrate recognition accuracy on genuine documents.
