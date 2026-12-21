// The Lab under a look (design 46, stage 1): the real Lab screens, unchanged, with the look's dark tokens. The look
// is named on <html> so the Lab's own code needs no change; it is taken off again when the screen is left.
import { useEffect } from "react";
import { useParams } from "react-router";
import { LabLayout } from "../lab/LabLayout";
import { lookOf } from "./looks";

export function LabLook() {
  const look = lookOf(useParams().look).id;
  useEffect(() => {
    document.documentElement.dataset.look = look;
    return () => {
      delete document.documentElement.dataset.look;
    };
  }, [look]);
  return <LabLayout />;
}
