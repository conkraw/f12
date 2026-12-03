PICU Handoff ROS alignment update

The ROS SmartList in the attending attestation is now left aligned.

Installation
1. Extract this ZIP.
2. In your f12 repository, replace templates/attending_attestation.docx with the enclosed file of the same name.
3. Restart or refresh the app, then click Generate note to create a fresh Word document.

This is a template update for the current v6.132 app. It does not need a new app.py.
The progress-note template already left-aligns the ROS SmartList.

Validation: Generated a Word attestation, reopened it successfully, and visually checked both pages. The source template was also rendered and checked. Only the ROS paragraph alignment changed.
