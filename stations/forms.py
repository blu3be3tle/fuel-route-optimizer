from django import forms


class ManualVerificationForm(forms.Form):
    confirm_identity = forms.BooleanField(
        required=True,
        label="I confirm this is the same fuel station identified by the source record.",
    )
    confirm_location = forms.BooleanField(
        required=True,
        label="I confirm the displayed coordinates identify this station location.",
    )
    evidence_note = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={"rows": 4}),
        label="Verification evidence note",
        help_text="Describe what you checked to confirm station identity and location.",
    )
    evidence_source = forms.CharField(
        required=True,
        max_length=500,
        label="Evidence source or reference",
        help_text="Enter the source name, URL, document, or other reference.",
    )
    measured_distance_meters = forms.FloatField(
        required=False,
        min_value=0,
        label="Measured distance in meters (optional)",
    )


class CandidateResolutionForm(forms.Form):
    candidate_index = forms.TypedChoiceField(
        required=True,
        coerce=int,
        label="Saved Geoapify candidate",
    )
    confirm_identity = forms.BooleanField(
        required=True,
        label="I confirm this candidate is the same business as the CSV station.",
    )
    confirm_location = forms.BooleanField(
        required=True,
        label="I confirm this candidate is the station's physical location.",
    )
    evidence_note = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={"rows": 4}),
        label="Resolution evidence note",
    )
    evidence_source = forms.CharField(
        required=True,
        max_length=500,
        label="Evidence source or reference",
    )

    def __init__(self, *args, candidates, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["candidate_index"].choices = [
            (
                str(index),
                f"Candidate {index + 1}: {candidate.get('name', '')} — "
                f"{candidate.get('formatted', '')} "
                f"({candidate.get('latitude')}, {candidate.get('longitude')})",
            )
            for index, candidate in enumerate(candidates)
            if isinstance(candidate, dict)
        ]
