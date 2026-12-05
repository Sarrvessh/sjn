# Playground design

The playground uses a light measurement-sheet layout for prompt and constraint editing. Output panes use a pine-toned dark surface so text changes remain easy to track during streaming. Green denotes selection and grammar acceptance. Rejection is shown in text and brick red.

The viewport starts with request controls and two output panes. The inspection band sits directly below the output panes and shows the selected parser state next to the candidate table. The same task order is preserved when panels stack on mobile. The interface uses system typography for controls and monospace for source, token IDs, and scores.

Run actions hold their position while generation proceeds. The latest token follows live output until the operator selects an earlier step. Previous and next move through the retained trace, and the before and after controls switch the candidate set at that step.
